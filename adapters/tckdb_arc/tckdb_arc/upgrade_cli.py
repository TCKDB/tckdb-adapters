"""Command line of the ARC ``output.yml`` upgrader.

Usage::

    tckdb-arc-upgrade-output /path/to/project /path/to/upgraded_output.yml [--overwrite]

Upgrades the schema 1.3 ``output/output.yml`` of a finished ARC project to schema 1.4, or adds to a 1.4 one the keys an
earlier 1.4 writer did not emit (:mod:`tckdb_arc.output_upgrade`). Unlike the rest of ``tckdb_arc`` this command needs
ARC importable, one that writes schema 1.4; without it the command says so and exits with status 1.
"""

import argparse
import sys

from tckdb_arc._arc_optional import OptionalArcUnavailable, require_arc_output_upgrade
from tckdb_arc.output_upgrade_schema import OutputUpgradeError


def main(argv=None):
    """Parse the command line and upgrade the document, exiting with a message if it cannot be upgraded."""
    parser = argparse.ArgumentParser(prog='tckdb-arc-upgrade-output',
                                     description='Upgrade the schema 1.3 output.yml of a finished ARC run to '
                                                 'schema 1.4, from the restart.yml of the same run, or add to a '
                                                 '1.4 one the keys an earlier 1.4 writer did not emit. The '
                                                 "project's own output.yml is never replaced. Needs an importable "
                                                 'ARC that writes schema 1.4.')
    parser.add_argument('project_directory', help='The project directory, holding output/output.yml and '
                                                  'restart.yml (optional for a 1.4 document).')
    parser.add_argument('output_path', help='Where to write the upgraded document.')
    parser.add_argument('--overwrite', action='store_true',
                        help="Replace an existing file at output_path (never the project's output.yml).")
    args = parser.parse_args(argv)
    try:
        output_upgrade = require_arc_output_upgrade()
        output_upgrade.upgrade_output_yml(args.project_directory, args.output_path, overwrite=args.overwrite)
    except (OptionalArcUnavailable, OutputUpgradeError) as e:
        sys.exit(f'Not upgraded: {e}')
    print(f'Wrote {args.output_path}')


if __name__ == '__main__':
    main()
