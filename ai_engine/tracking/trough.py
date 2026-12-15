"""
Locate and size a subsidence trough from the tilt of a few surface sensors.

The ground is modelled with the Gaussian influence function used in mining
subsidence work (Knothe): sinking w(r) = W * exp(-pi r^2 / R^2). Each sensor
measures the gradient of that surface where it stands. A grid of hypotheses
(centre, radius) is weighed against all sensors together, with the depth W
integrated out, so the answer comes with its uncertainty and the centre may lie
where there is no sensor. The same hypotheses show where one more sensor would
disagree most between them, which is where it would teach the most.

Sinking is in mm, distances in m, gradients in mm/m.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
from scipy.special import ndtr

MAX_DEPTH_MM = 1000.0
RADII_M = (10.0, 13.0, 16.0, 20.0, 24.0, 28.0, 33.0, 39.0, 46.0, 55.0)
GRID_STEPS = 33
SAMPLES = 1500
# How far one sensor gradient is expected to stray from the model, in mm/m.
NOISE_FLOOR = 0.5
# Real troughs are not perfectly round, which shifts the fitted centre. The
# stated circle is widened by this share of the trough radius to allow for it;
# set on tuning seeds 3000-3099, separate from the evaluation seeds.
SHAPE_MARGIN = 0.3
# Fit improvement (chi-square) needed to report movement; set on quiet
# simulations by ai_engine/evaluation/trough_eval.py.
DETECTION_THRESHOLD = 15.7


def gradient_from_tilt(
    tilt_x_deg: float, tilt_y_deg: float, heading_deg: float = 0.0
) -> tuple[float, float]:
    """
    Change in accelerometer tilt since baseline -> sinking gradient in site axes.

    Assumes the sensor is mounted flat, z up, with its x axis turned
    ``heading_deg`` anticlockwise from the site x axis. An accelerometer reads
    a negative angle on an axis whose far end has gone down.
    """
    local_x = -math.tan(math.radians(tilt_x_deg)) * 1000.0
    local_y = -math.tan(math.radians(tilt_y_deg)) * 1000.0
    angle = math.radians(heading_deg)
    return (
        local_x * math.cos(angle) - local_y * math.sin(angle),
        local_x * math.sin(angle) + local_y * math.cos(angle),
    )


def unit_gradient(
    points: np.ndarray, centres: np.ndarray, radii: np.ndarray
) -> np.ndarray:
    """Gradient at each point for a 1 mm trough; shape (hypotheses, points, 2)."""
    offset = points[None, :, :] - centres[:, None, :]
    scale = math.pi / radii[:, None] ** 2
    decay = np.exp(-scale * np.sum(offset**2, axis=2))
    return -2.0 * scale[:, :, None] * offset * decay[:, :, None]


def max_slope(depth_mm: float, radius_m: float) -> float:
    """Steepest gradient of a trough, in mm/m."""
    return depth_mm * math.sqrt(2.0 * math.pi) / radius_m * math.exp(-0.5)


@dataclass(frozen=True)
class Estimate:
    state: str  # QUIET, ONE_SENSOR or SINKING
    evidence: float
    centre_x_m: float | None = None
    centre_y_m: float | None = None
    centre_uncertainty_m: float | None = None  # holds 90% of the probability
    depth_mm: float | None = None
    depth_low_mm: float | None = None
    depth_high_mm: float | None = None
    radius_m: float | None = None
    max_slope_mm_per_m: float | None = None
    next_sensor: tuple[float, float] | None = None


class TroughTracker:
    """Fits one site. ``positions`` are sensor (x, y) coordinates in metres."""

    def __init__(
        self,
        width_m: float,
        height_m: float,
        *,
        noise_floor: float = NOISE_FLOOR,
        threshold: float = DETECTION_THRESHOLD,
        max_depth_mm: float = MAX_DEPTH_MM,
    ) -> None:
        self.width_m = width_m
        self.height_m = height_m
        self.noise_floor = noise_floor
        self.threshold = threshold
        self.max_depth_mm = max_depth_mm
        margin = 0.125 * max(width_m, height_m)
        xs = np.linspace(-margin, width_m + margin, GRID_STEPS)
        ys = np.linspace(-margin, height_m + margin, GRID_STEPS)
        x, y, r = np.meshgrid(xs, ys, np.array(RADII_M), indexing="ij")
        self._centres = np.column_stack([x.ravel(), y.ravel()])
        self._radii = r.ravel()
        self._cache: dict[bytes, np.ndarray] = {}

    def _fit(self, positions: np.ndarray, gradients: np.ndarray):
        key = positions.tobytes()
        basis = self._cache.get(key)
        if basis is None:
            if len(self._cache) >= 8:
                self._cache.clear()
            basis = unit_gradient(positions, self._centres, self._radii)
            basis = self._cache[key] = basis.reshape(len(self._radii), -1)
        observed = gradients.ravel()
        power = np.maximum(np.einsum("ij,ij->i", basis, basis), 1e-12)
        best_depth = basis @ observed / power
        clipped = np.clip(best_depth, 0.0, self.max_depth_mm)
        total = float(observed @ observed)
        error = total - 2 * clipped * (basis @ observed) + clipped**2 * power
        evidence = (total - float(error.min())) / self.noise_floor**2
        return basis, power, best_depth, error, evidence

    def estimate(
        self, positions: np.ndarray, gradients: np.ndarray, *, seed: int = 0
    ) -> Estimate:
        positions = np.asarray(positions, dtype=float)
        gradients = np.asarray(gradients, dtype=float)
        _, power, best_depth, error, evidence = self._fit(positions, gradients)
        if evidence < self.threshold:
            return Estimate(state="QUIET", evidence=evidence)

        # If the signal vanishes without the strongest sensor, only it saw it.
        state = "SINKING"
        strongest = int(np.argmax(np.linalg.norm(gradients, axis=1)))
        rest = np.arange(len(positions)) != strongest
        if self._fit(positions[rest], gradients[rest])[4] < self.threshold:
            state = "ONE_SENSOR"

        # Widen the noise when the model cannot explain the sensors that well.
        sigma = max(
            self.noise_floor,
            math.sqrt(float(error.min()) / gradients.size),
        )
        spread = sigma / np.sqrt(power)
        inside = ndtr((self.max_depth_mm - best_depth) / spread) - ndtr(-best_depth / spread)
        unclipped_error = float(np.sum(gradients**2)) - best_depth**2 * power
        log_weight = (
            -unclipped_error / (2 * sigma**2)
            + np.log(spread)
            + np.log(np.maximum(inside, 1e-300))
        )
        weight = np.exp(log_weight - log_weight.max())
        weight /= weight.sum()

        rng = np.random.default_rng(seed)
        chosen = rng.choice(len(weight), size=SAMPLES, p=weight)
        centres = self._centres[chosen]
        radii = self._radii[chosen]
        depths = np.clip(
            rng.normal(best_depth[chosen], spread[chosen]), 0.0, self.max_depth_mm
        )
        centre = np.median(centres, axis=0)
        cell = (self.width_m * 1.25) / (GRID_STEPS - 1)
        spread_90 = max(
            float(np.quantile(np.linalg.norm(centres - centre, axis=1), 0.9)), cell
        )
        uncertainty = math.hypot(spread_90, SHAPE_MARGIN * float(np.median(radii)))
        low, depth, high = np.quantile(depths, [0.05, 0.5, 0.95])
        radius = float(np.median(radii))
        return Estimate(
            state=state,
            evidence=evidence,
            centre_x_m=float(centre[0]),
            centre_y_m=float(centre[1]),
            centre_uncertainty_m=uncertainty,
            depth_mm=float(depth),
            depth_low_mm=float(low),
            depth_high_mm=float(high),
            radius_m=radius,
            max_slope_mm_per_m=max_slope(float(depth), radius),
            next_sensor=self._next_sensor(positions, centres, radii, depths),
        )

    def _next_sensor(self, positions, centres, radii, depths) -> tuple[float, float]:
        xs = np.linspace(0.0, self.width_m, 17)
        ys = np.linspace(0.0, self.height_m, 17)
        candidates = np.array([(x, y) for x in xs for y in ys])
        nearest = np.min(
            np.linalg.norm(candidates[:, None] - positions[None], axis=2), axis=1
        )
        candidates = candidates[nearest >= 0.08 * max(self.width_m, self.height_m)]
        # Repeated draws of one hypothesis are pooled, with their mean depth.
        pooled, where, count = np.unique(
            np.column_stack([centres, radii]), axis=0,
            return_inverse=True, return_counts=True,
        )
        depth = np.bincount(where.ravel(), weights=depths) / count
        predicted = unit_gradient(candidates, pooled[:, :2], pooled[:, 2])
        predicted *= depth[:, None, None]
        share = count / count.sum()
        mean = np.einsum("h,hcd->cd", share, predicted)
        disagreement = np.einsum("h,hcd->c", share, (predicted - mean) ** 2)
        best = candidates[int(np.argmax(disagreement))]
        return float(best[0]), float(best[1])


def forecast(
    days: list[float], depths: list[float], limit_mm: float, *, window: int = 12
) -> dict[str, float | bool | None]:
    """
    Rate now and days until ``limit_mm``, from the recent depth history.

    A curve is used while sinking speeds up, a straight line otherwise.
    """
    result = {"rate_mm_per_day": None, "accelerating": False, "days_to_limit": None}
    if len(days) < 4:
        return result
    t = np.array(days[-window:], dtype=float)
    w = np.array(depths[-window:], dtype=float)
    t = t - t[-1]
    curve, rate, level = np.polyfit(t, w, 2)
    # Curvature must account for at least 2 mm over the window to be believed.
    if curve * t[0] ** 2 / 4.0 >= 2.0 and rate > 0:
        result["accelerating"] = True
    else:
        curve = 0.0
        rate, level = np.polyfit(t, w, 1)
    result["rate_mm_per_day"] = float(rate)
    remaining = None
    if w[-1] >= limit_mm or (level >= limit_mm and rate > 0):
        remaining = 0.0
    elif curve > 0:
        remaining = (
            -rate + math.sqrt(rate**2 - 4 * curve * (level - limit_mm))
        ) / (2 * curve)
    elif rate > 0.1:
        remaining = (limit_mm - level) / rate
    if remaining is not None and 0 <= remaining <= 365:
        result["days_to_limit"] = float(remaining)
    return result
