"""Whether TCKDB will take a file as an ``output_log``, decided before it is sent.

TCKDB refuses an ``output_log`` whose first ``OUTPUT_LOG_SIGNATURE_WINDOW`` bytes carry no program banner it knows
(422 ``output_log_signature_unrecognized``; a refusal inside a bundle refuses the whole deposit). The table and the
rule are ``tckdb_schemas.output_log_signature``, imported here as they ship: nothing in this repository copies the
banners, so a program TCKDB learns to recognise is recognised here at the next pin.

A file that fails the check is not sent as an ``output_log``. It is sent as an ``ancillary`` artifact (TCKDB stores
it and reads nothing from it), under a name the ``ancillary`` kind takes (:func:`ancillary_filename`), never inline.
"""

from __future__ import annotations

from pathlib import Path

from tckdb_schemas.output_log_signature import OUTPUT_LOG_SIGNATURE_WINDOW, output_log_program

__all__ = ["OUTPUT_LOG_SIGNATURE_WINDOW", "output_log_program", "output_log_program_of_file"]


def output_log_program_of_file(path: str | Path) -> str | None:
    """The program TCKDB reads ``path`` as, from the first window of the file, or ``None`` when it recognises none.

    ``None`` is also returned for a file that cannot be read: it cannot be sent as a log either.
    """
    try:
        with Path(path).open("rb") as handle:
            head = handle.read(OUTPUT_LOG_SIGNATURE_WINDOW)
    except OSError:
        return None
    return output_log_program(head)
