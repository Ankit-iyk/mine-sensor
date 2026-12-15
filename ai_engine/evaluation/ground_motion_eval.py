"""
Calibrate and test the two-speed detector on simulated week-long episodes.

Thresholds are chosen on calibration seeds only and then applied unchanged to
separate test seeds, including conditions the calibration never saw. The
simulation works on one-minute blocks. Its noise figures are assumptions, not
measurements of any sensor, so the results bound nothing in the field.

    python -m ai_engine.evaluation.ground_motion_eval
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import repeat
import math
import os
from pathlib import Path

import numpy as np

from ai_engine.detection.ground_motion import (
    BLOCKS_PER_DAY,
    EVALUATE_EVERY_BLOCKS,
    PERSISTENT_EVALUATIONS,
    Block,
    TiltTrendDetector,
)

DAYS = 7
ONSET_DAY = 3.0
CALIBRATION_SEEDS = range(1000, 1200)
TEST_SEEDS = range(9000, 9100)
TARGET_FALSE_ALARM_FRACTION = 0.02
RATES = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0)  # deg/day


@dataclass(frozen=True)
class Condition:
    name: str
    tempco_mg_per_c: float = 0.5  # accelerometer offset drift, +/- this much
    swing_c: tuple[float, float] = (2.0, 8.0)  # daily half-amplitude
    walk_scale: float = 1.0  # bias random walk multiplier
    lag_hours: float = 0.0  # temperature sensor lag behind the MEMS die
    has_temperature: bool = True
    curvature_mg_per_c2: float = 0.0  # non-linear part of offset drift


NOMINAL = Condition("nominal")
NO_TEMPERATURE = Condition("no temperature sensor", has_temperature=False)
SHIFTED = (
    Condition("double temperature drift", tempco_mg_per_c=1.0),
    Condition("large daily swing", swing_c=(8.0, 14.0)),
    Condition("triple random walk", walk_scale=3.0),
    Condition("1 h temperature lag", lag_hours=1.0),
    Condition("45 min temperature lag", lag_hours=0.75),
    Condition("3 h temperature lag (beyond the search)", lag_hours=3.0),
    Condition("non-linear temperature drift", curvature_mg_per_c2=0.02),
)


def simulate(seed: int, rate: float, condition: Condition) -> list[Block]:
    """One node for DAYS days; creep of ``rate`` deg/day starts at ONSET_DAY."""
    rng = np.random.default_rng(seed)
    count = DAYS * BLOCKS_PER_DAY
    times = np.arange(count) / BLOCKS_PER_DAY

    weather = np.interp(
        times, np.arange(DAYS + 1), np.cumsum(rng.normal(0, 1.0, DAYS + 1))
    )
    phase = rng.uniform(0, 2 * np.pi)
    swing = rng.uniform(*condition.swing_c)
    temperature = 28.0 + weather + swing * np.sin(2 * np.pi * times + phase)
    reported = np.interp(times - condition.lag_hours / 24.0, times, temperature)
    reported = reported + rng.normal(0, 0.1, count)

    tempco = rng.uniform(-1, 1, 2) * condition.tempco_mg_per_c
    thermal = np.degrees(np.outer(temperature - 28.0, tempco * 1e-3))
    if condition.curvature_mg_per_c2:
        curve = rng.uniform(-1, 1, 2) * condition.curvature_mg_per_c2
        thermal = thermal + np.degrees(
            np.outer((temperature - 28.0) ** 2, curve * 1e-3)
        )
    walk_per_day = rng.uniform(0.003, 0.01) * condition.walk_scale
    walk = np.cumsum(
        rng.normal(0, walk_per_day / math.sqrt(BLOCKS_PER_DAY), (count, 2)), axis=0
    )
    white = rng.normal(0, 0.002, (count, 2))

    direction = rng.uniform(0, 2 * np.pi)
    creep = np.outer(
        rate * np.clip(times - ONSET_DAY, 0, None),
        [math.cos(direction), math.sin(direction)],
    )

    # Shocks: one to three a day. A fifth of them shift the sensor itself.
    shock = np.zeros(count, dtype=bool)
    steps = np.zeros((count, 2))
    for day in range(DAYS):
        for _ in range(rng.integers(1, 4)):
            index = day * BLOCKS_PER_DAY + int(rng.integers(0, BLOCKS_PER_DAY))
            shock[index] = True
            if rng.random() < 0.2:
                angle = rng.uniform(0, 2 * np.pi)
                size = rng.uniform(0.08, 0.5)
                steps[index:] += size * np.array([math.cos(angle), math.sin(angle)])

    tilt = 1.0 + thermal + walk + white + creep + steps
    return [
        Block(
            float(times[i]),
            float(tilt[i, 0]),
            float(tilt[i, 1]),
            float(reported[i]) if condition.has_temperature else None,
            bool(shock[i]),
        )
        for i in range(count)
    ]


def rate_history(blocks: list[Block]) -> tuple[np.ndarray, np.ndarray]:
    """Hourly (time, estimated rate) from the real detector; NaN while warming up."""
    detector = TiltTrendDetector(rate_threshold=math.inf)
    times, rates = [], []
    for index, block in enumerate(blocks, start=1):
        detector.add(block)
        if index % EVALUATE_EVERY_BLOCKS == 0:
            times.append(block.time_days)
            value = detector.rate_deg_per_day
            rates.append(np.nan if value is None else value)
    return np.array(times), np.array(rates)


def rate_history_no_compensation(blocks: list[Block]):
    """Baseline: plain straight-line slope over the same 2-day window."""
    values = np.array([[b.time_days, b.tilt_x, b.tilt_y] for b in blocks])
    size = 2 * BLOCKS_PER_DAY
    times, rates = [], []
    for end in range(EVALUATE_EVERY_BLOCKS, len(values) + 1, EVALUATE_EVERY_BLOCKS):
        times.append(values[end - 1, 0])
        if end < size:
            rates.append(np.nan)
            continue
        window = values[end - size:end]
        slope = np.polyfit(window[:, 0], window[:, 1:3], 1)[0]
        rates.append(float(np.hypot(*slope)))
    return np.array(times), np.array(rates)


def offset_history(blocks: list[Block]):
    """Baseline: distance from the first day's mean tilt."""
    values = np.array([[b.time_days, b.tilt_x, b.tilt_y] for b in blocks])
    reference = values[:BLOCKS_PER_DAY, 1:3].mean(axis=0)
    index = np.arange(EVALUATE_EVERY_BLOCKS, len(values) + 1, EVALUATE_EVERY_BLOCKS) - 1
    times = values[index, 0]
    distance = np.hypot(*(values[index, 1:3] - reference).T)
    distance[times < 2.0] = np.nan
    return times, distance


def persistent_level(history: np.ndarray) -> float:
    """Largest threshold this episode would still alarm at."""
    levels = [
        np.min(history[i:i + PERSISTENT_EVALUATIONS])
        for i in range(len(history) - PERSISTENT_EVALUATIONS + 1)
    ]
    return float(np.nanmax(levels))


def first_alarm(times, history, threshold) -> float | None:
    run = 0
    for time, value in zip(times, history):
        run = run + 1 if value > threshold else 0
        if run >= PERSISTENT_EVALUATIONS:
            return float(time)
    return None


METHODS = {
    "two-speed detector": rate_history,
    "slope, no compensation": rate_history_no_compensation,
    "offset from day 1": offset_history,
}


def _levels(seed: int, condition: Condition) -> dict[str, float]:
    blocks = simulate(seed, 0.0, condition)
    return {
        name: persistent_level(method(blocks)[1])
        for name, method in METHODS.items()
    }


def _alarms(seed, rate, condition, thresholds) -> dict[str, float | None]:
    blocks = simulate(seed, rate, condition)
    return {
        name: first_alarm(
            *method(blocks), thresholds[name, condition.has_temperature]
        )
        for name, method in METHODS.items()
    }


def calibrate(pool, seeds) -> dict[tuple[str, bool], float]:
    thresholds = {}
    for has_temperature, condition in ((True, NOMINAL), (False, NO_TEMPERATURE)):
        episodes = list(pool.map(_levels, seeds, repeat(condition), chunksize=4))
        for name in METHODS:
            thresholds[name, has_temperature] = float(
                np.quantile(
                    [episode[name] for episode in episodes],
                    1 - TARGET_FALSE_ALARM_FRACTION,
                )
            )
    return thresholds


def evaluate(pool, condition, seeds, thresholds, rates=RATES) -> list[dict]:
    rows = []
    for rate in (0.0, *rates):
        episodes = list(
            pool.map(
                _alarms,
                seeds,
                repeat(rate),
                repeat(condition),
                repeat(thresholds),
                chunksize=4,
            )
        )
        for name in METHODS:
            alarms = [episode[name] for episode in episodes]
            # With creep, an alarm before onset is a false alarm, not a detection.
            early = sum(a is not None and a < ONSET_DAY for a in alarms)
            hits = [a - ONSET_DAY for a in alarms if a is not None and a >= ONSET_DAY]
            fraction = (
                sum(a is not None for a in alarms) if rate == 0.0 else len(hits)
            ) / len(alarms)
            rows.append({
                "condition": condition.name,
                "method": name,
                "rate": rate,
                "alarm_fraction": fraction,
                "early_fraction": early / len(alarms),
                "median_delay_days": float(np.median(hits)) if rate and hits else None,
            })
    return rows


def report(thresholds, rows) -> str:
    lines = [
        "# Two-speed detector: simulated evaluation",
        "",
        "Generated by `python -m ai_engine.evaluation.ground_motion_eval`. These are",
        "simulation results under assumed noise. They are not evidence of field",
        "performance.",
        "",
        f"- Calibration: seeds {CALIBRATION_SEEDS.start}-{CALIBRATION_SEEDS.stop - 1}, "
        f"threshold set for {TARGET_FALSE_ALARM_FRACTION:.0%} of quiet node-weeks to alarm.",
        f"- Test: seeds {TEST_SEEDS.start}-{TEST_SEEDS.stop - 1}, {DAYS}-day episodes, "
        f"creep starts on day {ONSET_DAY:g}.",
        "- Every episode has one to three shocks a day; a fifth of them shift the sensor.",
        "- Alarm cells show the share of episodes; with creep, median delay is in brackets.",
        "",
        "## Thresholds",
        "",
        "| Method | With temperature | Without temperature |",
        "|---|---:|---:|",
    ]
    for name in METHODS:
        unit = "deg" if name.startswith("offset") else "deg/day"
        lines.append(
            f"| {name} | {thresholds[name, True]:.3f} {unit} "
            f"| {thresholds[name, False]:.3f} {unit} |"
        )
    header = "| Method | False alarms (no creep) | " + " | ".join(
        f"{rate:g} deg/day" for rate in RATES
    ) + " |"
    for condition in dict.fromkeys(row["condition"] for row in rows):
        lines += ["", f"## {condition}", "", header,
                  "|---|---:|" + "---:|" * len(RATES)]
        for name in METHODS:
            cells = []
            for row in rows:
                if row["condition"] != condition or row["method"] != name:
                    continue
                text = f"{row['alarm_fraction']:.0%}"
                if row["median_delay_days"] is not None:
                    text += f" ({row['median_delay_days']:.1f} d)"
                cells.append(text)
            lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/evaluation/ground_motion/results.md"),
    )
    parser.add_argument("--calibrate-only", action="store_true")
    args = parser.parse_args()
    with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2) - 1)) as pool:
        thresholds = calibrate(pool, CALIBRATION_SEEDS)
        for key, value in thresholds.items():
            print(key, round(value, 4))
        if args.calibrate_only:
            return
        rows = []
        for condition in (NOMINAL, NO_TEMPERATURE, *SHIFTED):
            rows += evaluate(pool, condition, TEST_SEEDS, thresholds)
            print("done:", condition.name, flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    text = report(thresholds, rows)
    args.output.write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
