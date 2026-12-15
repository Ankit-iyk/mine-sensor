"""
Do the predicted chances match what then happens? Simulation only.

    python -m ai_engine.evaluation.prediction_eval

Writes docs/evaluation/prediction/results.md. The speed spread was chosen on
seeds 3000-3059; the tables use seeds 8500-8619.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from ai_engine.evaluation.trough_eval import layout, observe, truth
from ai_engine.tracking.prediction import LEVELS, futures
from ai_engine.tracking.trough import TroughTracker

LIMIT_MM = 150.0
DAYS = 40
TUNING_SEEDS = range(3000, 3060)
TEST_SEEDS = range(8500, 8620)
SHAPES = ("speeding up", "steady", "slowing down")
OUTPUT = Path(__file__).parents[2] / "docs" / "evaluation" / "prediction" / "results.md"


def true_depth(shape: str, rng):
    """Depth over time. Real mine subsidence often slows as it completes."""
    start = 4
    if shape == "speeding up":
        growth = rng.uniform(0.25, 0.8)
        return lambda day: growth * max(0.0, day - start) ** 2
    if shape == "steady":
        rate = rng.uniform(4.0, 10.0)
        return lambda day: rate * max(0.0, day - start)
    final, middle, scale = rng.uniform(90, 220), rng.uniform(16, 24), rng.uniform(2.5, 5)

    def s_curve(day):
        base = 1.0 / (1.0 + math.exp(middle / scale))
        return final * (1.0 / (1.0 + math.exp((middle - day) / scale)) - base)

    return s_curve


def simulate(seeds) -> list[tuple[str, list[dict], list[float]]]:
    """(shape, confirmed history as the tracker saw it, true depth per day)."""
    tracker = TroughTracker(80.0, 80.0)
    points = layout(3)
    episodes = []
    for index, seed in enumerate(seeds):
        rng = np.random.default_rng(seed)
        shape = SHAPES[index % len(SHAPES)]
        centre, radius, _ = truth(rng)
        depth = true_depth(shape, rng)
        history, streak = [], 0
        for day in range(DAYS):
            gradient = observe(points, centre, radius, depth(day), rng)
            result = tracker.estimate(points, gradient, seed=day)
            streak = streak + 1 if result.state == "SINKING" else 0
            if streak >= 3:
                history.append(
                    {"day": day, "depth_mm": result.depth_mm,
                     "low_mm": result.depth_low_mm, "high_mm": result.depth_high_mm}
                )
        episodes.append((shape, history, [depth(day) for day in range(DAYS + 11)]))
    return episodes


def score(episodes, spread: float):
    """Chances given, what happened, and whether the range held the truth."""
    chances, happened, inside = [], [], {3: [], 5: [], 10: []}
    for shape, history, depth in episodes:
        for count in range(4, len(history) + 1):
            paths = futures(history[:count], spread=spread, seed=count)
            today = history[count - 1]["day"]
            low, high = np.quantile(paths, [0.1, 0.9], axis=0)
            for ahead in inside:
                inside[ahead].append(
                    (shape, low[ahead - 1] <= depth[today + ahead] <= high[ahead - 1])
                )
            for _, share in LEVELS:
                level = share * LIMIT_MM
                # Only levels not yet reached are predictions.
                if max(p["depth_mm"] for p in history[:count]) >= level:
                    continue
                if depth[today] >= level:
                    continue
                for ahead in (3, 10):
                    chances.append((shape, float(np.mean(paths[:, ahead - 1] >= level))))
                    happened.append(depth[today + ahead] >= level)
    return chances, np.array(happened, dtype=float), inside


def report(episodes, spread: float) -> list[str]:
    chances, happened, inside = score(episodes, spread)
    given = np.array([c for _, c in chances])
    lines = ["## When it gives a chance, how often does it happen?", "",
             "| Chance given | Times | It happened |", "|---|---:|---:|"]
    for lower, upper, name in ((0, 0.2, "under 20%"), (0.2, 0.4, "20-40%"),
                               (0.4, 0.6, "40-60%"), (0.6, 0.8, "60-80%"),
                               (0.8, 1.01, "over 80%")):
        chosen = (given >= lower) & (given < upper)
        if chosen.any():
            lines.append(f"| {name} | {chosen.sum()} | {happened[chosen].mean():.0%} |")
    lines += ["", "## By kind of sinking", "",
              "| Kind | Mean chance given | Share that happened | "
              "True depth inside 80% range: 3 / 5 / 10 days |", "|---|---:|---:|---:|"]
    for shape in SHAPES:
        chosen = np.array([s == shape for s, _ in chances])
        cover = " / ".join(
            f"{np.mean([ok for s, ok in inside[ahead] if s == shape]):.0%}"
            for ahead in (3, 5, 10)
        )
        lines.append(
            f"| {shape} | {given[chosen].mean():.0%} | {happened[chosen].mean():.0%} | {cover} |"
        )
    return lines


def main() -> None:
    text = [
        "# Risk prediction: simulated evaluation", "",
        "Generated by `python -m ai_engine.evaluation.prediction_eval`. Simulated",
        "sinking seen through 9 noisy tilt sensors; not field results. 120 episodes,",
        "one prediction per confirmed day, risk levels at 25, 50 and 100% of 150 mm.", "",
        *report(simulate(TEST_SEEDS), _spread()), "",
    ]
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text("\n".join(text), encoding="utf-8")
    print("\n".join(text))


def _spread() -> float:
    from ai_engine.tracking import prediction

    return prediction.SPEED_SPREAD


if __name__ == "__main__":
    main()
