import math

import pytest

from tools.tabletop_survey import check_directions, simulated_board, spots, survey, tilt_of

import numpy as np


def test_simulated_survey_finds_the_dent():
    places = spots(60, 60, 3, 3)
    read, ask = simulated_board(places, (40.0, 20.0))
    report = survey(read, places, 60, 60, simulated=True, ask=ask)
    assert report["source"] == "survey-simulated" and report["state"] == "SINKING"
    found = report["estimate"]
    assert math.dist((found["centre_x_m"], found["centre_y_m"]), (40, 20)) < 6
    assert 6 < found["depth_mm"] < 20  # the dent is 12 mm


def test_a_moving_sensor_is_rejected():
    shaking = np.tile([0.0, 0.0, 9.81], (150, 1))
    shaking[::2, 2] += 1.0
    with pytest.raises(ValueError):
        tilt_of(shaking)


def test_direction_check_catches_a_turned_module():
    def reader(tilts):
        values = iter(tilts)

        def read():
            x, y = np.sin(np.radians(next(values)))
            return np.tile(np.array([x, y, math.sqrt(1 - x * x - y * y)]) * 9.81, (150, 1))

        return read

    quiet = lambda _: ""
    assert check_directions(reader([(0, 0), (6, 0), (0, 6)]), quiet)
    assert not check_directions(reader([(0, 0), (0, 6), (6, 0)]), quiet)
