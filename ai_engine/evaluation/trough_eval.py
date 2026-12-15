"""
Simulated evaluation of the trough tracker.

    python -m ai_engine.evaluation.trough_eval

Writes docs/evaluation/tracking/results.md. The detection threshold is chosen
on calibration seeds and every table uses different test seeds.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy.special import erf

from ai_engine.tracking.trough import TroughTracker, forecast, unit_gradient

SITE_M = 80.0
CALIBRATION_SEEDS = range(2000, 2400)
# Seeds 3000-3099 were used to tune the margin on the uncertainty circle.
TEST_SEEDS = range(8000, 8300)
OUTPUT = Path(__file__).parents[2] / "docs" / "evaluation" / "tracking" / "results.md"


def layout(per_side: int) -> np.ndarray:
    line = np.linspace(10.0, SITE_M - 10.0, per_side)
    return np.array([(x, y) for x in line for y in line])


def truth(rng):
    return (
        rng.uniform(15, SITE_M - 15, 2),
        rng.uniform(18, 40),
        rng.uniform(60, 250),
    )


def sinking_gradient(points, centre, radius, depth, shape, rng):
    if shape == "circle":
        one = unit_gradient(points, centre[None], np.array([radius]))[0]
        return depth * one
    angle = rng.uniform(0, math.pi)
    turn = np.array(
        [[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]]
    )

    def surface(p):
        u, v = ((p - centre) @ turn).T
        if shape == "elongated":  # twice as long as wide
            a, b = radius * 1.4, radius * 0.7
            return depth * np.exp(-math.pi * ((u / a) ** 2 + (v / b) ** 2))

        # Knothe solution for a rectangular worked panel, twice as long as wide.
        def strip(x, half):
            k = math.sqrt(math.pi) / radius
            return 0.5 * (erf(k * (x + half)) - erf(k * (x - half)))

        peak = strip(0.0, radius) * strip(0.0, radius / 2)
        return depth * strip(u, radius) * strip(v, radius / 2) / peak

    step = 1e-3
    return np.column_stack(
        [
            (surface(points + shift) - surface(points - shift)) / (2 * step)
            for shift in (np.array([step, 0.0]), np.array([0.0, step]))
        ]
    )


def observe(points, centre, radius, depth, rng, *, noise=0.5, shape="circle",
            survey_error=0.0, heading_error=0.0, disturbed=False):
    actual = points + rng.normal(0, survey_error, points.shape)
    gradient = sinking_gradient(actual, centre, radius, depth, shape, rng)
    for index, angle in enumerate(np.radians(rng.normal(0, heading_error, len(points)))):
        c, s = math.cos(angle), math.sin(angle)
        gradient[index] = np.array([[c, -s], [s, c]]) @ gradient[index]
    gradient = gradient + rng.normal(0, noise, gradient.shape)
    if disturbed:
        angle = rng.uniform(0, 2 * math.pi)
        gradient[rng.integers(len(points))] += 6.0 * np.array(
            [math.cos(angle), math.sin(angle)]
        )
    return gradient


def calibrate() -> float:
    """Threshold exceeded by 1% of quiet nine-sensor sites."""
    tracker = TroughTracker(SITE_M, SITE_M, threshold=math.inf)
    points = layout(3)
    evidence = [
        tracker.estimate(
            points, np.random.default_rng(seed).normal(0, 0.5, points.shape)
        ).evidence
        for seed in CALIBRATION_SEEDS
    ]
    return float(np.quantile(evidence, 0.99))


def run(tracker, per_side, **conditions):
    points = layout(per_side)
    errors, naive, depth_errors, covered, seen = [], [], [], [], 0
    for seed in TEST_SEEDS:
        rng = np.random.default_rng(seed)
        centre, radius, depth = truth(rng)
        gradient = observe(points, centre, radius, depth, rng, **conditions)
        result = tracker.estimate(points, gradient, seed=seed)
        if result.state != "SINKING":
            continue
        seen += 1
        error = math.dist(centre, (result.centre_x_m, result.centre_y_m))
        errors.append(error)
        naive.append(math.dist(centre, points[np.argmax(np.linalg.norm(gradient, axis=1))]))
        depth_errors.append(abs(result.depth_mm - depth) / depth)
        covered.append(error <= result.centre_uncertainty_m)
    return (
        f"{seen / len(TEST_SEEDS):.0%} | {np.median(errors):.1f} m | "
        f"{np.median(naive):.1f} m | {np.median(depth_errors):.0%} | "
        f"{np.mean(covered):.0%}"
    )


def quiet(tracker, per_side, *, noise=0.5, disturbed=False) -> str:
    points = layout(per_side)
    states = []
    for seed in TEST_SEEDS:
        rng = np.random.default_rng(seed)
        gradient = observe(points, np.zeros(2), 20.0, 0.0, rng, noise=noise,
                           disturbed=disturbed)
        states.append(tracker.estimate(points, gradient, seed=seed).state)
    return (
        f"{states.count('SINKING') / len(states):.0%} | "
        f"{states.count('ONE_SENSOR') / len(states):.0%}"
    )


def placement(tracker) -> list[str]:
    """Median centre error after adding a fifth sensor to a 2 x 2 array."""
    base = layout(2)
    errors = {"no fifth sensor": [], "random position": [], "middle of site": [],
              "advised position": []}
    for seed in TEST_SEEDS:
        rng = np.random.default_rng(seed)
        centre, radius, depth = truth(rng)
        first = observe(base, centre, radius, depth, rng)
        before = tracker.estimate(base, first, seed=seed)
        if before.state == "QUIET":
            continue
        choices = {
            "random position": rng.uniform(0, SITE_M, 2),
            "middle of site": np.array([SITE_M / 2, SITE_M / 2]),
            "advised position": np.array(before.next_sensor),
        }
        errors["no fifth sensor"].append(
            math.dist(centre, (before.centre_x_m, before.centre_y_m))
        )
        noise = rng.normal(0, 0.5, 2)
        for name, place in choices.items():
            added = sinking_gradient(place[None], centre, radius, depth, "circle", rng)
            points = np.vstack([base, place])
            after = tracker.estimate(points, np.vstack([first, added + noise]), seed=seed)
            if after.state == "QUIET":
                errors[name].append(math.dist(centre, (SITE_M / 2, SITE_M / 2)))
            else:
                errors[name].append(
                    math.dist(centre, (after.centre_x_m, after.centre_y_m))
                )
    trials = len(errors["no fifth sensor"])
    return [f"Starting from a 2 x 2 array, over {trials} troughs it noticed:", "",
            "| Choice | Median centre error | 90th percentile |", "|---|---:|---:|"] + [
        f"| {name} | {np.median(values):.1f} m | {np.quantile(values, 0.9):.1f} m |"
        for name, values in errors.items()
    ]


def forecasting(tracker) -> list[str]:
    """Error of "days until 150 mm" on sinking that speeds up."""
    points = layout(3)
    cases = []
    for seed in TEST_SEEDS[:40]:
        rng = np.random.default_rng(seed)
        centre, radius, _ = truth(rng)
        growth = rng.uniform(0.25, 0.8)
        days, depths = [], []
        for day in range(45):
            depth = growth * max(0, day - 4) ** 2
            if depth > 220:
                break
            gradient = observe(points, centre, radius, depth, rng)
            result = tracker.estimate(points, gradient, seed=day)
            if result.state == "SINKING":
                days.append(day)
                depths.append(result.depth_mm)
        cases.append((days, depths, 4 + math.sqrt(150 / growth)))
    rows = []
    for ahead in (5, 3):
        errors = []
        for days, depths, crossing in cases:
            known = sum(day <= crossing - ahead for day in days)
            predicted = forecast(days[:known], depths[:known], 150)["days_to_limit"]
            if predicted is not None:
                errors.append(predicted - (crossing - days[known - 1]))
        errors = np.array(errors)
        rows.append(
            f"| {ahead} days before | {len(errors)} of {len(cases)} | "
            f"{np.median(np.abs(errors)):.1f} days | {np.mean(errors > 3):.0%} |"
        )
    return rows


def main() -> None:
    threshold = calibrate()
    tracker = TroughTracker(SITE_M, SITE_M, threshold=threshold)
    head = (
        "| Condition | Found | Centre error | Strongest-sensor guess | "
        "Depth error | Centre inside stated circle |\n|---|---:|---:|---:|---:|---:|"
    )
    cases = [
        ("9 sensors, matches model", 3, {}),
        ("4 sensors", 2, {}),
        ("16 sensors", 4, {}),
        ("9 sensors, 3x noise", 3, {"noise": 1.5}),
        ("9 sensors, elongated trough", 3, {"shape": "elongated"}),
        ("9 sensors, rectangular panel", 3, {"shape": "panel"}),
        ("9 sensors, positions off by 2 m", 3, {"survey_error": 2.0}),
        ("9 sensors, headings off by 10 degrees", 3, {"heading_error": 10.0}),
        ("9 sensors, one sensor disturbed", 3, {"disturbed": True}),
    ]
    lines = [
        "# Trough tracker: simulated evaluation",
        "",
        "Generated by `python -m ai_engine.evaluation.trough_eval`. Simulation only:",
        "an 80 m x 80 m site, troughs 18-40 m radius and 60-250 mm deep, 0.5 mm/m",
        "gradient noise. Medians over the troughs found. These are not field results.",
        "",
        f"Detection threshold from calibration seeds: {threshold:.1f}. The circle margin",
        "was tuned on further seeds that do not appear in these tables.",
        "",
        head,
    ]
    lines += [f"| {name} | {run(tracker, n, **kw)} |" for name, n, kw in cases]
    lines += [
        "",
        "## Quiet ground (9 sensors)",
        "",
        "| Condition | Reported as sinking | Reported as one sensor only |",
        "|---|---:|---:|",
        f"| Normal noise | {quiet(tracker, 3)} |",
        f"| 2x noise | {quiet(tracker, 3, noise=1.0)} |",
        f"| One sensor disturbed | {quiet(tracker, 3, disturbed=True)} |",
        "",
        "## Where to put a fifth sensor",
        "",
        *placement(tracker),
        "",
        "## Forecast: days until 150 mm (9 sensors)",
        "",
        "| When asked | Forecast available | Median error | Late by over 3 days |",
        "|---|---:|---:|---:|",
        *forecasting(tracker),
        "",
    ]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
