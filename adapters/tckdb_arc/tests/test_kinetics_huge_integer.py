"""An integer too large for a float in a kinetics record (a YAML ``10**400``) is a malformed number, not a crash.

``float()`` raises ``OverflowError`` on such an integer. ``tckdb_core.kinetics_block.arrhenius_fields`` reports it as
the same ``MALFORMED`` finding as any other value that is not a number, so the one field is left out (and logged) and
the rest of the reaction is built. The exception is ``A``: an integer too large for a float is not finite, so the
record is withheld as it is for an infinite ``A`` (``kinetics_arrhenius_a_not_positive``).
"""

import logging

import pytest
from tckdb_schemas.workflows.computed_reaction_upload import ComputedReactionUploadRequest

from _contract import contract_validate
from test_arc_schema_1_3_levels import _adapter, _reaction_payload
from test_kinetics_declarations import _doc

HUGE = 10 ** 400

#: ARC's key for each quantity, and the keys of the block that go with it (a magnitude is never sent without its unit,
#: ``dEa`` is sent only beside the Ea it is stated in, and the kind of ``dA`` with ``dA``).
FIELDS = [("n", ("n",)), ("Tmin_k", ("tmin_k",)), ("Tmax_k", ("tmax_k",)),
          ("dn", ("n_uncertainty",)), ("dA", ("a_uncertainty", "a_uncertainty_kind")),
          ("Ea", ("reported_ea", "reported_ea_units", "d_reported_ea"))]


def _build(tmp_path, **kinetics):
    payload = _reaction_payload(_adapter(tmp_path), _doc(**kinetics), [])
    contract_validate(ComputedReactionUploadRequest, payload)
    return payload


@pytest.mark.parametrize(("key", "fields"), FIELDS)
def test_a_huge_integer_leaves_out_its_field_and_keeps_the_rest(tmp_path, caplog, key, fields):
    baseline = _build(tmp_path)
    (base_block,) = baseline["kinetics"]
    assert fields[0] in base_block
    with caplog.at_level(logging.WARNING):
        payload = _build(tmp_path, **{key: HUGE})
    (block,) = payload["kinetics"]
    assert not set(fields) & set(block)
    assert f"malformed {key}=" in caplog.text
    # Nothing else of the reaction changed (the determination's key is a hash of the rate, so it moves with it).
    assert {k: v for k, v in payload.items() if k != "kinetics"} == {k: v for k, v in baseline.items() if k != "kinetics"}
    left = {*fields, "determination"}
    assert {k: v for k, v in block.items() if k not in left} == {k: v for k, v in base_block.items() if k not in left}


@pytest.mark.parametrize("a", [HUGE, -HUGE], ids=["huge", "huge_negative"])
def test_a_huge_integer_a_withholds_the_record_as_an_infinite_a_does(tmp_path, a):
    """The warning and its context are those of an infinite A (``test_kinetics_a_not_positive``)."""
    warnings = []
    payload = _reaction_payload(_adapter(tmp_path), _doc(A=a), warnings)
    assert "kinetics" not in payload
    (warning,) = [w for w in warnings if w["code"] == "kinetics_not_sent_a_not_positive"]
    assert warning["context"]["server_code"] == "kinetics_arrhenius_a_not_positive"
