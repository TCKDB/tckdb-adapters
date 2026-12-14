"""CLI entry point for the CHEMKIN importer (M4/M5).

    tckdb-chemkin-import chem.inp --thermo therm.dat --transport tran.dat \
        --species-dict species_dictionary.txt --species-map map.csv \
        --mechanism-name GRI-Mech --mechanism-version 3.0 \
        [--dry-run | --upload] [--base-url URL] [--json]

Stages 1-4 run offline; only ``--upload`` contacts a live TCKDB instance.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .identity import (
    IdentityResolutionError,
    IdentityResolver,
    dictionary_labels_in_use,
    parse_species_dictionary,
    parse_species_map_csv,
)
from .normalizer import normalize_mechanism
from .parser import parse_mechanism, parse_thermo_file
from .payloads import ImportConfig, build_all_payloads
from .transport import parse_transport_file


class _InputError(Exception):
    """An input the run cannot use. Its message is the one line printed after ``INPUT ERROR:``."""


def _one_ascii_line(text: str) -> str:
    return " ".join(text.split()).encode("ascii", "backslashreplace").decode("ascii")


def _read(path: str | None, what: str) -> str | None:
    """The text of an input file (UTF-8), or an :class:`_InputError` naming the file and the reason."""
    if not path:
        return None
    try:
        return Path(path).read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise _InputError(
            f"cannot read the {what} file {ascii(path)}: it is not valid UTF-8 ({exc.reason} at byte {exc.start})"
        ) from None
    except OSError as exc:
        raise _InputError(f"cannot read the {what} file {ascii(path)}: {exc.strerror or type(exc).__name__}") from None


def _parsed(what: str, path: str, parse, text: str):
    """``parse(text)``; an error the parser raises for malformed input becomes an :class:`_InputError`.

    The parsers raise :class:`ChemkinParseError` and ``ValueError`` (a number that is not one,
    a transport row that is short). A thermo card that cannot be read, including one whose first
    line states fewer than two temperatures, and a reaction-section keyword line with too few
    values are :class:`ChemkinParseError`. The ``IndexError`` handler stays as a last resort for a
    line the parsers did not expect.
    """
    try:
        return parse(text)
    except ValueError as exc:
        raise _InputError(f"cannot parse the {what} file {ascii(path)}: {exc}") from None
    except IndexError as exc:
        raise _InputError(f"cannot parse the {what} file {ascii(path)}: a line is malformed ({exc})") from None


def _unchecked_note(count: int) -> str:
    if count == 1:
        return "Species dictionary: 1 block the mechanism does not use was not checked."
    return f"Species dictionary: {count} blocks the mechanism does not use were not checked."


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tckdb-chemkin-import")
    p.add_argument("mechanism", help="CHEMKIN mechanism file (chem.inp)")
    p.add_argument("--thermo", help="Separate NASA-7 thermo file (therm.dat)")
    p.add_argument("--transport", help="Transport file (tran.dat)")
    p.add_argument("--species-dict", help="RMG species_dictionary.txt")
    p.add_argument("--species-map", help="CSV map: name,smiles,charge,multiplicity (charge may be empty)")
    p.add_argument("--mechanism-name", help="Mechanism name (workflow_tool_release)")
    p.add_argument("--mechanism-version", help="Mechanism version")
    p.add_argument("--mechanism-id", help="Stable id for idempotency (default: name)")
    p.add_argument(
        "--scientific-origin",
        default="experimental",
        choices=["experimental", "estimated", "computed"],
    )
    p.add_argument("--allow-pseudo", action="store_true",
                   help="Permit pseudo species: species declared in the species map with no SMILES and a "
                        "stated charge and multiplicity (name,,charge,multiplicity). A name with no such "
                        "row stays unmapped.")
    p.add_argument("--upload", action="store_true", help="POST to a live TCKDB API.")
    p.add_argument("--dry-run", action="store_true",
                   help="Build payloads + idempotency keys without sending.")
    p.add_argument("--base-url", help="TCKDB base URL (else $TCKDB_BASE_URL).")
    p.add_argument("--json", action="store_true", help="Emit machine-readable JSON.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    notes: list[str] = []
    try:
        rc = _run(args, notes)
    except _InputError as exc:
        print(f"INPUT ERROR: {_one_ascii_line(str(exc))}", file=sys.stderr)
        rc = 2
    for note in notes:
        print(note, file=sys.stderr)
    return rc


def _print_summary(args: argparse.Namespace, mech, payloads, summary: dict) -> None:
    if args.json:
        print(json.dumps(summary, indent=2))
    else:
        print(f"Parsed {len(mech.species)} species, {len(mech.reactions)} reactions.")
        print(f"Payloads: {payloads.counts()}")
        for w in payloads.warnings:
            print(f"  WARN: {w}")
        if payloads.kinetics_withheld:
            print(f"Kinetics records not sent ({len(payloads.kinetics_withheld)}; TCKDB would refuse them):")
            for where, code in payloads.kinetics_withheld:
                print(f"  {where} ({code})")
        if payloads.duplicate_groups_skipped:
            print(f"Kinetics DUPLICATE groups not sent ({len(payloads.duplicate_groups_skipped)}):")
            for g in payloads.duplicate_groups_skipped:
                print(f"  {g.equation} (lines {', '.join(map(str, g.line_numbers))})")
        if payloads.thermo_withheld:
            print(f"Thermo cards not sent ({len(payloads.thermo_withheld)}; phase is not gas):")
            for name, phase in payloads.thermo_withheld:
                print(f"  {ascii(name)} (phase {ascii(phase)})")
        if "upload" in summary:
            print(f"Upload: {summary['upload']}")


def _run(args: argparse.Namespace, notes: list[str]) -> int:
    # Every file is read first: one that cannot be read stops the run at once.
    mechanism_text = _read(args.mechanism, "mechanism")
    thermo_text = _read(args.thermo, "thermo")
    transport_text = _read(args.transport, "transport")
    species_map_text = _read(args.species_map, "species-map")
    species_dict_text = _read(args.species_dict, "species-dictionary")

    mech = _parsed("mechanism", args.mechanism, parse_mechanism, mechanism_text)
    if thermo_text is not None:
        mech.thermo.update(
            _parsed(
                "thermo",
                args.thermo,
                lambda text: parse_thermo_file(text, notes=mech.parse_warnings),
                thermo_text,
            )
        )
    if transport_text is not None:
        mech.transport = _parsed("transport", args.transport, parse_transport_file, transport_text)

    resolver = IdentityResolver(allow_pseudo=args.allow_pseudo)
    # Both parsers append every invalid row and block to resolver.problems, so one
    # run reports all of them together with the unmapped and the unstated species.
    if species_map_text is not None:
        resolver.csv_map = parse_species_map_csv(
            species_map_text, problems=resolver.problems, allow_pseudo=args.allow_pseudo
        )
    if species_dict_text is not None:
        # Only the blocks the mechanism can use are checked (a dictionary may also hold
        # species of another phase); the others are counted and reported in one line.
        resolver.rmg_dict = parse_species_dictionary(
            species_dict_text,
            problems=resolver.problems,
            names=dictionary_labels_in_use(mech, resolver.csv_map),
        )
        if resolver.rmg_dict.unchecked_blocks:
            notes.append(_unchecked_note(resolver.rmg_dict.unchecked_blocks))

    config = ImportConfig(
        scientific_origin=args.scientific_origin,
        mechanism_name=args.mechanism_name,
        mechanism_version=args.mechanism_version,
    )

    try:
        # Structure identity first, so a units problem found while normalising cannot
        # hide the structure report. build_all_payloads resolves again; that is cheap.
        resolver.resolve_mechanism(mech)
        normalized = normalize_mechanism(mech)
        payloads = build_all_payloads(mech, resolver, config, normalized=normalized)
    except IdentityResolutionError as exc:
        print(f"IDENTITY ERROR: {exc}", file=sys.stderr)
        return 2
    except ValueError as exc:
        # Structure identity is reported above. What reaches here is another unreadable
        # input value found while normalising or building (for example an unknown units token).
        raise _InputError(str(exc)) from None

    summary = {
        "counts": payloads.counts(),
        "warnings": payloads.warnings,
        "kinetics_withheld": [{"record": where, "code": code} for where, code in payloads.kinetics_withheld],
        "duplicate_groups_skipped": [
            {"equation": g.equation, "lines": g.line_numbers, "kind": g.kind, "reason": g.reason}
            for g in payloads.duplicate_groups_skipped
        ],
        "thermo_withheld": [{"species": name, "phase": phase} for name, phase in payloads.thermo_withheld],
    }

    if args.upload or args.dry_run:
        from tckdb_client import TCKDBClient  # lazy

        mech_id = args.mechanism_id or args.mechanism_name or Path(args.mechanism).stem
        from .uploader import upload_payloads

        try:
            if args.dry_run:
                report = upload_payloads(payloads, client=None, mechanism_id=mech_id, dry_run=True)
            else:
                import os

                base_url = args.base_url or os.environ.get("TCKDB_BASE_URL")
                api_key = os.environ.get("TCKDB_API_KEY")
                with TCKDBClient(base_url, api_key=api_key) as client:
                    report = upload_payloads(payloads, client=client, mechanism_id=mech_id)
        except ValueError as exc:
            # A shared or over-long idempotency key stops the run before any request. The warnings found so
            # far are still shown, then the one input error.
            _print_summary(args, mech, payloads, summary)
            raise _InputError(str(exc)) from None
        summary["upload"] = report.summary()

    _print_summary(args, mech, payloads, summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
