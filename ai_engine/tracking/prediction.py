"""
Where the depth may go next, and the chance of reaching each risk level.

Many plausible futures are drawn: each redraws the past depths within their
ranges, fits a straight or bending trend, and then varies the speed. The spread of those futures is the uncertainty shown.
"""

from __future__ import annotations

from typing import Any

import numpy as np

# Risk levels as shares of the site's depth limit. These are settings of this
# prototype, not an engineering standard.
LEVELS = (("Watch", 0.25), ("Warning", 0.5), ("Danger", 1.0))
HORIZON_DAYS = 10
MEMBERS = 500
WINDOW = 12
MIN_POINTS = 4
# How much the sinking speed may differ in future from the fitted one (log
# standard deviation); set on tuning seeds by ai_engine/evaluation/prediction_eval.py.
SPEED_SPREAD = 0.35


def futures(
    history: list[dict[str, float]], *, spread: float | None = None, seed: int = 0
) -> np.ndarray | None:
    """Depth in mm for days 1..HORIZON_DAYS ahead; shape (MEMBERS, days)."""
    if len(history) < MIN_POINTS:
        return None
    recent = history[-WINDOW:]
    day = np.array([p["day"] for p in recent], dtype=float)
    depth = np.array([p["depth_mm"] for p in recent], dtype=float)
    # The stated range is 90%, about 3.3 standard deviations.
    deviation = np.maximum(
        [(p["high_mm"] - p["low_mm"]) / 3.3 for p in recent], 1.0
    )
    t = day - day[-1]
    rng = np.random.default_rng(seed)
    drawn = depth + rng.standard_normal((MEMBERS, len(t))) * deviation

    weight = 1.0 / deviation
    line = np.column_stack([np.ones_like(t), t]) * weight[:, None]
    bent = np.column_stack([np.ones_like(t), t, t**2]) * weight[:, None]
    straight = np.linalg.lstsq(line, (drawn * weight).T, rcond=None)[0]
    curved = np.linalg.lstsq(bent, (drawn * weight).T, rcond=None)[0]
    # Half the futures follow the straight trend and half the curve, which may
    # bend either way; the bend may not persist as strongly as it has so far.
    bending = rng.random(MEMBERS) < 0.5
    level = np.where(bending, curved[0], straight[0])
    rate = np.maximum(np.where(bending, curved[1], straight[1]), 0.0)
    curve = np.where(bending, curved[2], 0.0) * rng.uniform(0.0, 1.0, MEMBERS)

    # Start between the fitted trend and the latest reading.
    latest = depth[-1] + rng.standard_normal(MEMBERS) * deviation[-1]
    start = np.maximum(0.5 * np.maximum(level, 0.0) + 0.5 * latest, 0.0)
    ahead = np.arange(1, HORIZON_DAYS + 1, dtype=float)
    speed = np.exp(
        rng.normal(0.0, SPEED_SPREAD if spread is None else spread, MEMBERS)
    )
    steps = speed[:, None] * (rate[:, None] * ahead + curve[:, None] * ahead**2)
    # Sunken ground does not come back up.
    return start[:, None] + np.maximum.accumulate(np.maximum(steps, 0.0), axis=1)


def predict(
    history: list[dict[str, float]],
    limit_mm: float,
    *,
    spread: float | None = None,
) -> dict[str, Any] | None:
    """Range for each coming day and the outlook for every risk level."""
    paths = futures(history, spread=spread)
    if paths is None:
        return None
    today = history[-1]["day"]
    low, middle, high = np.quantile(paths, [0.1, 0.5, 0.9], axis=0)
    levels = []
    for name, share in LEVELS:
        depth = share * limit_mm
        reached = next((p["day"] for p in history if p["depth_mm"] >= depth), None)
        over = paths >= depth
        chance = over.mean(axis=0)
        likely = np.flatnonzero(chance >= 0.5)
        levels.append(
            {
                "name": name,
                "depth_mm": depth,
                "reached_day": reached,
                "chance_3_days": 1.0 if reached is not None else float(chance[2]),
                "chance_10_days": 1.0 if reached is not None else float(chance[-1]),
                "likely_day": (
                    today + int(likely[0]) + 1
                    if reached is None and likely.size
                    else None
                ),
            }
        )
    return {
        "days": [
            {
                "day": today + i + 1,
                "low_mm": float(low[i]),
                "depth_mm": float(middle[i]),
                "high_mm": float(high[i]),
            }
            for i in range(HORIZON_DAYS)
        ],
        "levels": levels,
    }
