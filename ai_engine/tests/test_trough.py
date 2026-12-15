import math

import numpy as np
import pytest

from ai_engine.tracking.trough import (
    TroughTracker,
    forecast,
    gradient_from_tilt,
    unit_gradient,
)

GRID = np.array([(x, y) for x in (10.0, 40.0, 70.0) for y in (10.0, 40.0, 70.0)])


@pytest.fixture(scope="module")
def tracker():
    return TroughTracker(80, 80)


def _trough(centre, radius, depth, noise=0.3, seed=1):
    clean = depth * unit_gradient(GRID, np.array([centre]), np.array([radius]))[0]
    return clean + np.random.default_rng(seed).normal(0, noise, GRID.shape)


def test_finds_a_trough_between_sensors(tracker):
    result = tracker.estimate(GRID, _trough((52.0, 27.0), 28.0, 150.0))
    assert result.state == "SINKING"
    assert math.dist((result.centre_x_m, result.centre_y_m), (52, 27)) < 5
    assert result.depth_low_mm < 150 < result.depth_high_mm


def test_quiet_ground_is_quiet(tracker):
    noise = np.random.default_rng(2).normal(0, 0.3, GRID.shape)
    assert tracker.estimate(GRID, noise).state == "QUIET"


def test_one_disturbed_sensor_is_not_called_sinking(tracker):
    gradients = np.zeros_like(GRID)
    gradients[4] = (8.0, 0.0)
    assert tracker.estimate(GRID, gradients).state == "ONE_SENSOR"


def test_advised_sensor_is_on_the_site_and_new(tracker):
    result = tracker.estimate(GRID, _trough((60.0, 60.0), 25.0, 120.0))
    place = np.array(result.next_sensor)
    assert np.all((place >= 0) & (place <= 80))
    assert np.linalg.norm(GRID - place, axis=1).min() >= 6


def test_accelerometer_tilt_points_towards_the_sinking():
    # The +x end goes down, so the accelerometer angle falls and sinking rises.
    east, north = gradient_from_tilt(-0.5, 0.0)
    assert east == pytest.approx(8.73, abs=0.01) and north == pytest.approx(0)
    # The same reading from a sensor turned 90 degrees points north.
    east, north = gradient_from_tilt(-0.5, 0.0, heading_deg=90)
    assert east == pytest.approx(0, abs=1e-9) and north == pytest.approx(8.73, abs=0.01)


def test_forecast_days_to_limit_and_acceleration():
    days = list(range(10))
    steady = forecast(days, [10.0 * d for d in days], 150)
    assert steady["days_to_limit"] == pytest.approx(6, abs=0.1)
    assert not steady["accelerating"]
    speeding = forecast(days, [float(d * d) for d in days], 150)
    assert speeding["accelerating"] and speeding["rate_mm_per_day"] > 9
    assert forecast(days, [5.0] * 10, 150)["days_to_limit"] is None
