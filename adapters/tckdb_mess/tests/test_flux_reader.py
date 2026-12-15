"""``read_flux_file`` and ``read_flux_for_barrier``: the file a ``Core Rotd`` names."""

import pytest

from tckdb_mess import MessReadError, parse_flux_file, read_flux_file, read_flux_for_barrier, read_mess_input
from tckdb_mess.warning_codes import MessReadErrorCode

FLUXES = {"vrctst_ch3_h/ch3_h_rotd.flux": 16.2491, "vrctst_ch3_h/rerun_sigma/ch3_h_rotd.flux": 16.2491,
          "vrctst_ch3_ch3/ch3_ch3_rotd.flux": 713.881, "vrctst_ch3_ch3/rerun_sigma/ch3_ch3_rotd.flux": 713.881}


@pytest.mark.parametrize("name, second_state", FLUXES.items())
def test_flux_file_is_179_energy_and_states_pairs(fx, name, second_state):
    flux = read_flux_file(fx / name)
    assert len(flux.energies) == len(flux.states) == 179
    assert (flux.energies[0], flux.states[0]) == (0.0, 0.0)
    assert flux.energies[1] == 6.95039 and flux.states[1] == second_state     # line 1 is zeroed by hand, line 2 is not
    assert flux.energies == tuple(sorted(flux.energies))
    assert flux.energy_unit == "1/cm"


def test_the_unit_comes_from_the_core_block_not_the_file():
    assert parse_flux_file("0 0\n1 2\n", units="kcal/mol").energy_unit == "kcal/mol"


@pytest.mark.parametrize("system, name", [("vrctst_ch3_h/rerun_sigma", "mess_rotd.inp"),
                                          ("vrctst_ch3_ch3", "mess_rotd.inp")])
def test_the_flux_file_a_barrier_names_is_found_beside_the_input(fx, system, name):
    mess = read_mess_input(fx / system / name)
    flux = read_flux_for_barrier(fx / system / name, mess.barrier("B1"))
    assert len(flux.energies) == 179 and flux.energy_unit == "1/cm"
    assert flux.source.endswith(mess.barrier("B1").species.core.rotd.file)


def test_a_barrier_that_is_not_rotd_is_refused(fx):
    mess = read_mess_input(fx / "pst_ch3_h/mess_pst.inp")
    with pytest.raises(ValueError, match="no Core Rotd"):
        read_flux_for_barrier(fx / "pst_ch3_h/mess_pst.inp", mess.barrier("B1"))


@pytest.mark.parametrize("text, fragment, line", [
    ("0 0\n1 2 3\n", "found 3 fields", 2),
    ("0 0\n1 x\n", "'x' is not a number", 2),
    ("0 0\n1 -5\n", "cannot be negative", 2),
    ("0 0\nnan 3\n", "is not finite", 2),
    ("\n\n", "holds no line", None),
])
def test_a_malformed_flux_file_raises_a_coded_error(text, fragment, line):
    with pytest.raises(MessReadError) as raised:
        parse_flux_file(text, source="f.flux")
    assert raised.value.code is MessReadErrorCode.FLUX_FILE_MALFORMED
    assert fragment in str(raised.value) and raised.value.line == line
