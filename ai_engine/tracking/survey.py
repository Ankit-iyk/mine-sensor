"""
Tabletop survey: one sensor moved between marked spots, before and after the
surface is pushed down.

A slope has no size unit, so the tracker is used unchanged with 1 cm on the
table standing for 1 m of site. Its depths are then 100 times the real ones.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from .trough import TroughTracker

SCALE = 100.0
MIN_SIDE_CM, MAX_SIDE_CM = 30.0, 120.0
# How well a hand-placed sensor repeats its own slope, in mm per metre.
PLACEMENT_NOISE = 3.0
# Depth is poorly pinned down by a few spots, and the fitted range is too narrow.
# In 100 simulated dents on 9 spots, 80% fell within 0.8 to 1.25 of the truth.
DEPTH_LOW, DEPTH_HIGH = 0.75, 1.35


def survey_report(
    width_cm: float,
    height_cm: float,
    sensors: list[tuple[str, float, float, float, float]],
    *,
    simulated: bool = False,
) -> dict[str, Any]:
    """``sensors`` holds (spot, x_cm, y_cm, gradient_x, gradient_y)."""
    tracker = TroughTracker(
        width_cm, height_cm, noise_floor=PLACEMENT_NOISE, max_depth_mm=1e5
    )
    result = tracker.estimate(
        np.array([[s[1], s[2]] for s in sensors], dtype=float),
        np.array([[s[3], s[4]] for s in sensors], dtype=float),
    )
    estimate = None
    if result.state == "SINKING":
        estimate = {
            "centre_x_m": result.centre_x_m,
            "centre_y_m": result.centre_y_m,
            "centre_uncertainty_m": result.centre_uncertainty_m,
            "depth_mm": result.depth_mm / SCALE,
            "depth_low_mm": min(result.depth_low_mm, DEPTH_LOW * result.depth_mm) / SCALE,
            "depth_high_mm": max(result.depth_high_mm, DEPTH_HIGH * result.depth_mm) / SCALE,
            "radius_m": result.radius_m,
            "max_slope_mm_per_m": result.max_slope_mm_per_m,
        }
    return {
        "source": "survey-simulated" if simulated else "survey",
        "state": result.state,
        "site": {"width_m": width_cm, "height_m": height_cm, "depth_limit_mm": 0},
        "sensors": [
            {"id": i, "x": x, "y": y, "slope_x": gx, "slope_y": gy}
            for i, x, y, gx, gy in sensors
        ],
        "estimate": estimate,
        "next_sensor": result.next_sensor if estimate else None,
        "history": [],
        "forecast": {
            "rate_mm_per_day": None,
            "accelerating": False,
            "days_to_limit": None,
        },
    }
