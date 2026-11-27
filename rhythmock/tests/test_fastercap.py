"""How far FasterCap, the optional field solver, can be trusted: on shapes whose
capacitance is known. A cube of side a has 0.6606782 * 4 pi e0 a, a thin square plate
0.3667896 * 4 pi e0 a (both from the literature, to all the digits given).

What these show, and why rhythmock runs it at a tight tolerance: the solver's
"tolerance" is the change from one mesh refinement to the next, not the error. Its
result comes from below; at 0.05 it is several per cent low.

Skipped where FasterCap has not been built (pixi run build-fastercap).
"""
import math

import pytest

from rhythmock import fastercap

pytestmark = pytest.mark.skipif(fastercap.program() is None, reason=f"FasterCap is not built here: {fastercap.HOW_TO_GET}")

FOUR_PI_E0 = 4 * math.pi * 8.8541878128e-12          # farad per metre
CUBE = 0.6606782 * FOUR_PI_E0
PLATE = 0.3667896 * FOUR_PI_E0


def cube(side=1.0):
    """The six faces of a cube with a corner at the origin."""
    faces = []
    for axis in range(3):
        for at in (0.0, side):
            corners = []
            for u, v in ((0, 0), (side, 0), (side, side), (0, side)):
                p = [0.0, 0.0, 0.0]
                p[axis], p[(axis + 1) % 3], p[(axis + 2) % 3] = at, u, v
                corners.append(tuple(p))
            faces.append(tuple(corners))
    return faces


def plate(side=1.0, z=0.0):
    return [((0, 0, z), (side, 0, z), (side, side, z), (0, side, z))]


def alone(panels, tolerance, **more):
    return fastercap.solve({"it": panels}, unit_m=1.0, tolerance=tolerance, **more).alone("it")


def test_a_cube_and_a_plate_come_out_right_at_a_tight_tolerance():
    assert alone(cube(), 0.002) == pytest.approx(CUBE, rel=0.01)
    assert alone(plate(), 0.002) == pytest.approx(PLATE, rel=0.01)


def test_the_result_comes_from_below_and_a_loose_tolerance_is_several_per_cent_low():
    loose, usual = alone(plate(), 0.05), alone(plate(), 0.01)
    assert loose < usual < PLATE
    assert 0.04 < 1 - loose / PLATE < 0.09          # measured: 6.3 % low
    assert 0.02 < 1 - usual / PLATE < 0.045         # measured: 3.3 % low
    assert 0.005 < 1 - alone(cube(), 0.01) / CUBE < 0.02          # measured: 1.4 % low


def test_size_and_insulator_scale_the_result():
    """A cube of 2 um in an insulator of 4: 2e-6 * 4 times the unit cube's."""
    small = fastercap.solve({"it": cube(2.0)}, unit_m=1e-6, permittivity=4.0, tolerance=0.01).alone("it")
    assert small == pytest.approx(alone(cube(), 0.01) * 2e-6 * 4.0, rel=1e-3)


def test_two_plates_face_to_face():
    """Two 10 x 10 plates 0.5 apart: the plate formula e0 A / d, and a little more for the edges."""
    s = fastercap.solve({"lower": plate(10.0), "upper": plate(10.0, z=0.5)}, unit_m=1.0, tolerance=0.01)
    formula = 8.8541878128e-12 * 100 / 0.5
    assert formula < s.between("lower", "upper") < 1.25 * formula
    assert s.between("upper", "lower") == s.between("lower", "upper") and s.between("lower", "nothing") == 0.0


def test_the_files_are_kept_where_asked(tmp_path):
    alone(cube(), 0.05, folder=tmp_path / "run")
    assert (tmp_path / "run" / "model.lst").read_text().splitlines()[1] == "C c0.txt 1 0 0 0"
    assert "Capacitance matrix is:" in (tmp_path / "run" / "fastercap_output.txt").read_text()


def test_a_panel_with_five_corners_is_refused():
    with pytest.raises(fastercap.FasterCapError, match="5 corners"):
        fastercap.solve({"it": [((0, 0, 0), (1, 0, 0), (2, 1, 0), (1, 2, 0), (0, 1, 0))]}, unit_m=1.0)
