"""
Ground tracking for one site: where it is sinking, how fast, and what is next.

With ``SITE_LAYOUT_PATH`` set, the answer comes from the tilt of real nodes.
Without it, a simulated site is replayed, one day every few seconds.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from ai_engine.tracking.prediction import LEVELS, predict
from ai_engine.tracking.trough import (
    TroughTracker,
    forecast,
    gradient_from_tilt,
    unit_gradient,
)

CONFIRMATIONS = 3  # consecutive evaluations before sinking is reported
DEMO_DAYS = 30
DEMO_SECONDS_PER_DAY = 3.0
DEMO_SITE = {"width_m": 80.0, "height_m": 80.0, "depth_limit_mm": 220.0}
DEMO_NODES = {
    f"T{row * 3 + column + 1}": (x, y)
    for row, y in enumerate((70.0, 40.0, 10.0))
    for column, x in enumerate((10.0, 40.0, 70.0))
}
_DEMO_CENTRE = np.array([54.0, 31.0])
_DEMO_RADIUS_M = 26.0
_DEMO_NOISE_MM_PER_M = 0.4


def demo_depth_mm(day: int) -> float:
    """Nothing for five days, then sinking that speeds up."""
    return 0.4 * max(0, day - 4) ** 2


class SiteTracker:
    """Keeps the history of one site and turns sensor gradients into a report."""

    def __init__(self, site: dict[str, float], source: str, noise: float) -> None:
        self.site = site
        self.source = source
        self.tracker = TroughTracker(
            site["width_m"], site["height_m"], noise_floor=noise
        )
        self.history: list[dict[str, float]] = []
        self.events: list[dict[str, Any]] = []
        self._streak = 0

    def _note(self, day: float, text: str) -> None:
        """Keep the first time each thing happened."""
        if all(event["text"] != text for event in self.events):
            self.events.append({"day": day, "text": text})

    def update(
        self, day: float, sensors: list[tuple[str, float, float, float, float]]
    ) -> dict[str, Any]:
        """``sensors`` holds (id, x, y, gradient_x, gradient_y)."""
        positions = np.array([[s[1], s[2]] for s in sensors])
        gradients = np.array([[s[3], s[4]] for s in sensors])
        result = self.tracker.estimate(positions, gradients, seed=int(day))
        self._streak = self._streak + 1 if result.state == "SINKING" else 0
        state = result.state
        if state == "SINKING" and self._streak < CONFIRMATIONS:
            state = "CHECKING"

        estimate = None
        # One sensor alone cannot place or size a trough.
        if state in ("CHECKING", "SINKING"):
            estimate = {
                key: getattr(result, key)
                for key in (
                    "centre_x_m", "centre_y_m", "centre_uncertainty_m",
                    "depth_mm", "depth_low_mm", "depth_high_mm", "radius_m",
                    "max_slope_mm_per_m",
                )
            }
        if state == "SINKING":
            point = {
                "day": day,
                "depth_mm": result.depth_mm,
                "low_mm": result.depth_low_mm,
                "high_mm": result.depth_high_mm,
            }
            if self.history and int(self.history[-1]["day"]) == int(day):
                self.history[-1] = point
            else:
                self.history.append(point)
            self._note(day, "Sinking confirmed")
            for name, share in LEVELS:
                if result.depth_mm >= share * self.site["depth_limit_mm"]:
                    self._note(day, f"{name} level reached")
        elif state == "ONE_SENSOR":
            self._note(day, "One sensor moved")
        elif state == "CHECKING":
            self._note(day, "Possible sinking, checking")

        return {
            "source": self.source,
            "day": day,
            "state": state,
            "site": self.site,
            "sensors": [
                {"id": i, "x": x, "y": y, "slope_x": gx, "slope_y": gy}
                for i, x, y, gx, gy in sensors
            ],
            "estimate": estimate,
            "next_sensor": result.next_sensor,
            "history": list(self.history),
            "events": list(self.events),
            "prediction": predict(self.history, self.site["depth_limit_mm"]),
            "forecast": forecast(
                [p["day"] for p in self.history],
                [p["depth_mm"] for p in self.history],
                self.site["depth_limit_mm"],
            ),
        }


class DemoScenario:
    """A repeating 30-day sinking event on a nine-sensor site."""

    def __init__(self) -> None:
        self._reports: list[dict[str, Any]] = []
        self._site = SiteTracker(DEMO_SITE, "demo", _DEMO_NOISE_MM_PER_M)

    def report(self, day: int) -> dict[str, Any]:
        positions = np.array(list(DEMO_NODES.values()))
        shape = unit_gradient(
            positions, _DEMO_CENTRE[None], np.array([_DEMO_RADIUS_M])
        )[0]
        while len(self._reports) <= day:
            today = len(self._reports)
            noise = np.random.default_rng(today).normal(
                0, _DEMO_NOISE_MM_PER_M, shape.shape
            )
            gradients = demo_depth_mm(today) * shape + noise
            self._reports.append(
                self._site.update(
                    today,
                    [
                        (name, x, y, float(g[0]), float(g[1]))
                        for (name, (x, y)), g in zip(DEMO_NODES.items(), gradients)
                    ],
                )
            )
        return self._reports[day]


class TrackingService:
    def __init__(self, layout_path: str = "") -> None:
        self._lock = threading.Lock()
        # The latest tabletop survey is shown until it is cleared.
        self.survey: dict[str, Any] | None = None
        self._layout = None
        self._demo = None
        self._real = None
        self._started = time.monotonic()
        if layout_path:
            self._layout = json.loads(Path(layout_path).read_text(encoding="utf-8"))
            self._real = SiteTracker(
                {
                    key: float(self._layout[key])
                    for key in ("width_m", "height_m", "depth_limit_mm")
                },
                "nodes",
                float(self._layout.get("noise_mm_per_m", 0.5)),
            )
            self._report: dict[str, Any] | None = None
            self._evaluated_hour = -1
        else:
            self._demo = DemoScenario()

    def current(
        self,
        tilt_changes: dict[str, tuple[float, float]],
        day: int | None = None,
    ) -> dict[str, Any]:
        """``day`` replays a chosen day of the simulated site."""
        with self._lock:
            if self.survey is not None:
                return self.survey
            if self._demo is not None:
                if day is not None:
                    return self._demo.report(min(max(day, 0), DEMO_DAYS - 1))
                day = int((time.monotonic() - self._started) / DEMO_SECONDS_PER_DAY)
                if day >= DEMO_DAYS:
                    self._demo, self._started, day = DemoScenario(), time.monotonic(), 0
                return self._demo.report(day)
            return self._from_nodes(tilt_changes, time.time())

    def _from_nodes(
        self, tilt_changes: dict[str, tuple[float, float]], now: float
    ) -> dict[str, Any]:
        sensors = []
        for node_id, place in self._layout["nodes"].items():
            if node_id in tilt_changes:
                gradient = gradient_from_tilt(
                    *tilt_changes[node_id], float(place.get("heading_deg", 0.0))
                )
                sensors.append((node_id, float(place["x"]), float(place["y"]), *gradient))
        if len(sensors) < 3:
            return {
                "source": "nodes",
                "state": "COLLECTING",
                "site": self._real.site,
                "sensors": [],
                "estimate": None,
                "next_sensor": None,
                "history": [],
                "forecast": forecast([], [], 0),
                "reporting": len(sensors),
            }
        hour = int(now // 3600)
        if hour != self._evaluated_hour:
            self._evaluated_hour = hour
            self._report = self._real.update(now / 86_400.0, sensors)
        return self._report
