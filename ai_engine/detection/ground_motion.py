"""
Two-speed ground-motion detector for one accelerometer node.

Fast path: samples that depart sharply from a one-minute block's median are
shocks. Their whole second is left out of the tilt estimate.

Slow path: one tilt value per minute, taken from the gravity vector. A trailing
window is regressed on time and temperature, and the time coefficient is the
tilt rate. A jump that coincides with a shock is reported as a step and removed,
so that a sensor shifted by a blast is not counted as creep.

A single accelerometer cannot tell a blast from any other shock, so this module
does not try to.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import logging
import math
from pathlib import Path

import numpy as np

_LOGGER = logging.getLogger(__name__)
STANDARD_GRAVITY = 9.80665
BLOCK_SECONDS = 60.0
BLOCKS_PER_DAY = 1440
SHOCK_THRESHOLD_G = 0.05
MIN_QUIET_SECONDS = 20
STEP_CONTEXT_BLOCKS = 10
STEP_THRESHOLD_DEG = 0.05
WINDOW_DAYS = 2.0
EVALUATE_EVERY_BLOCKS = 60
PERSISTENT_EVALUATIONS = 3
MIN_WINDOW_COVERAGE = 0.8
# Time offsets tried between the temperature reading and the tilt it explains.
TEMPERATURE_LAGS_MINUTES = (-120, -90, -60, -30, 0, 30, 60, 90, 120)
# Set on calibration seeds by ai_engine/evaluation/ground_motion_eval.py, for
# the simulated noise model described there. Recalibrate on real recordings.
RATE_THRESHOLD_WITH_TEMPERATURE = 0.024  # deg/day
RATE_THRESHOLD_WITHOUT_TEMPERATURE = 0.062  # deg/day


@dataclass(frozen=True)
class Block:
    """One minute of one node."""

    time_days: float
    tilt_x: float
    tilt_y: float
    temperature_c: float | None
    shock: bool


def reduce_block(
    time_days: float,
    seconds: np.ndarray,
    acceleration: np.ndarray,
    temperature_c: float | None = None,
) -> Block | None:
    """
    Summarise one block of raw samples.

    ``seconds`` is each sample's time within the block and ``acceleration`` is
    (n, 3) in m/s^2. Returns None when too little of the block is quiet.
    """
    acceleration = np.asarray(acceleration, dtype=float)
    second_index = np.floor(np.asarray(seconds, dtype=float)).astype(int)
    deviation_g = (
        np.linalg.norm(acceleration - np.median(acceleration, axis=0), axis=1)
        / STANDARD_GRAVITY
    )
    shocked = np.unique(second_index[deviation_g > SHOCK_THRESHOLD_G])
    quiet = ~np.isin(second_index, shocked)
    if np.unique(second_index[quiet]).size < MIN_QUIET_SECONDS:
        return None
    x, y, z = acceleration[quiet].mean(axis=0)
    return Block(
        time_days=time_days,
        tilt_x=math.degrees(math.atan2(x, math.hypot(y, z))),
        tilt_y=math.degrees(math.atan2(y, math.hypot(x, z))),
        temperature_c=temperature_c,
        shock=bool(shocked.size),
    )


def fit_rate(
    times: np.ndarray, tilt: np.ndarray, temperature: np.ndarray | None
) -> np.ndarray:
    """
    Tilt rate per axis (deg/day) with temperature or daily-cycle terms.

    A temperature sensor rarely tracks the sensing element exactly, so each
    offset in TEMPERATURE_LAGS_MINUTES is tried and the best-fitting one kept.
    """
    trend = [np.ones_like(times), times - times.mean()]
    if temperature is None:
        daily = [np.sin(2 * np.pi * times), np.cos(2 * np.pi * times)]
        design = np.column_stack(trend + daily)
        return np.linalg.lstsq(design, tilt, rcond=None)[0][1]

    margin = max(map(abs, TEMPERATURE_LAGS_MINUTES)) / 1440.0
    # Fit every lag on the same rows so that their errors are comparable.
    rows = (times >= times[0] + margin) & (times <= times[-1] - margin)
    best_error, best_rate = math.inf, None
    for lag in TEMPERATURE_LAGS_MINUTES:
        shifted = np.interp(times[rows] + lag / 1440.0, times, temperature)
        design = np.column_stack(
            [column[rows] for column in trend] + [shifted - shifted.mean()]
        )
        coefficients = np.linalg.lstsq(design, tilt[rows], rcond=None)[0]
        error = float(np.sum((design @ coefficients - tilt[rows]) ** 2))
        if error < best_error:
            best_error, best_rate = error, coefficients[1]
    return best_rate


class TiltTrendDetector:
    """Consumes one Block at a time and keeps the trailing window."""

    def __init__(
        self,
        rate_threshold: float | None = None,
        *,
        window_days: float = WINDOW_DAYS,
    ) -> None:
        self.rate_threshold = rate_threshold
        self.window_days = window_days
        # [time, corrected_x, corrected_y, temperature]
        self._window: deque[list[float]] = deque()
        self._offset = np.zeros(2)
        self._pre_shock: np.ndarray | None = None
        self._post_shock: list[np.ndarray] = []
        self._since_evaluation = 0
        self._exceeded = 0
        self.rate_deg_per_day: float | None = None
        self.alarm = False
        self.steps: list[tuple[float, float]] = []  # (time_days, size_deg)
        self._baseline: np.ndarray | None = None  # mean tilt of the first day

    @property
    def tilt_change_deg(self) -> tuple[float, float] | None:
        """Change since the first day, steps removed; a day is averaged."""
        if self._baseline is None:
            return None
        newest = self._window[-1][0]
        recent = [row[1:3] for row in self._window if row[0] > newest - 1.0]
        change = np.median(recent, axis=0) - self._baseline
        return float(change[0]), float(change[1])

    def add(self, block: Block) -> None:
        raw = np.array([block.tilt_x, block.tilt_y])
        if block.shock and self._pre_shock is None and self._window:
            recent = list(self._window)[-STEP_CONTEXT_BLOCKS:]
            self._pre_shock = np.median([row[1:3] for row in recent], axis=0)
        if self._pre_shock is not None:
            if block.shock:
                self._post_shock = []
            else:
                self._post_shock.append(raw - self._offset)
        temperature = (
            float("nan") if block.temperature_c is None else block.temperature_c
        )
        self._window.append(
            [block.time_days, *(raw - self._offset), temperature]
        )
        if len(self._post_shock) >= STEP_CONTEXT_BLOCKS:
            self._resolve_shock(block.time_days)
        while self._window[0][0] < block.time_days - self.window_days:
            self._window.popleft()
        if (
            self._baseline is None
            and block.time_days - self._window[0][0] >= 1.0
            and len(self._window) >= MIN_WINDOW_COVERAGE * BLOCKS_PER_DAY
        ):
            self._baseline = np.median([row[1:3] for row in self._window], axis=0)

        self._since_evaluation += 1
        if self._since_evaluation >= EVALUATE_EVERY_BLOCKS:
            self._since_evaluation = 0
            self._evaluate()

    def state(self) -> dict[str, object]:
        """Everything needed to continue after a restart."""
        return {
            "window": [[float(value) for value in row] for row in self._window],
            "offset": self._offset.tolist(),
            "pre_shock": None if self._pre_shock is None else self._pre_shock.tolist(),
            "post_shock": [value.tolist() for value in self._post_shock],
            "exceeded": self._exceeded,
            "rate_deg_per_day": self.rate_deg_per_day,
            "alarm": self.alarm,
            "steps": [list(step) for step in self.steps],
            "baseline": None if self._baseline is None else self._baseline.tolist(),
        }

    def restore(self, state: dict) -> None:
        self._window = deque(list(row) for row in state["window"])
        self._offset = np.array(state["offset"], dtype=float)
        pre_shock = state["pre_shock"]
        self._pre_shock = None if pre_shock is None else np.array(pre_shock)
        self._post_shock = [np.array(value) for value in state["post_shock"]]
        self._exceeded = int(state["exceeded"])
        self.rate_deg_per_day = state["rate_deg_per_day"]
        self.alarm = bool(state["alarm"])
        self.steps = [tuple(step) for step in state["steps"]]
        baseline = state.get("baseline")
        self._baseline = None if baseline is None else np.array(baseline)

    @property
    def just_evaluated(self) -> bool:
        return self._since_evaluation == 0

    def _resolve_shock(self, time_days: float) -> None:
        jump = np.median(self._post_shock, axis=0) - self._pre_shock
        size = float(np.hypot(*jump))
        if size > STEP_THRESHOLD_DEG:
            self.steps.append((time_days, size))
            self._offset = self._offset + jump
            for row in list(self._window)[-len(self._post_shock):]:
                row[1] -= jump[0]
                row[2] -= jump[1]
        self._pre_shock = None
        self._post_shock = []

    def _evaluate(self) -> None:
        values = np.array(self._window)
        span = values[-1, 0] - values[0, 0]
        expected = self.window_days * BLOCKS_PER_DAY
        if (
            span < 0.95 * self.window_days
            or len(values) < MIN_WINDOW_COVERAGE * expected
        ):
            self.rate_deg_per_day = None
            self._exceeded = 0
            self.alarm = False
            return
        temperature = values[:, 3]
        has_temperature = bool(np.all(np.isfinite(temperature)))
        rate = fit_rate(
            values[:, 0],
            values[:, 1:3],
            temperature if has_temperature else None,
        )
        self.rate_deg_per_day = float(np.hypot(*rate))
        threshold = self.rate_threshold
        if threshold is None:
            threshold = (
                RATE_THRESHOLD_WITH_TEMPERATURE
                if has_temperature
                else RATE_THRESHOLD_WITHOUT_TEMPERATURE
            )
        self._exceeded = (
            self._exceeded + 1 if self.rate_deg_per_day > threshold else 0
        )
        self.alarm = self._exceeded >= PERSISTENT_EVALUATIONS


class NodeMonitor:
    """Feeds one node's raw telemetry, at any sample rate, into the detector."""

    _MAX_SAMPLES_PER_BLOCK = 12_000  # 200 Hz for one minute

    def __init__(
        self,
        rate_threshold: float | None = None,
        *,
        state_path: Path | None = None,
    ) -> None:
        self.detector = TiltTrendDetector(rate_threshold)
        self.state_path = state_path
        if state_path is not None and state_path.is_file():
            try:
                self.detector.restore(
                    json.loads(state_path.read_text(encoding="utf-8"))
                )
            except (OSError, ValueError, KeyError, TypeError):
                _LOGGER.exception("Could not restore %s; starting over", state_path)
                self.detector = TiltTrendDetector(rate_threshold)
        self._block_index: int | None = None
        self._seconds: list[float] = []
        self._acceleration: list[tuple[float, float, float]] = []
        self._temperatures: list[float] = []

    def add(
        self,
        epoch_seconds: float,
        accel_x: float,
        accel_y: float,
        accel_z: float,
        temperature_c: float | None = None,
    ) -> None:
        index = int(epoch_seconds // BLOCK_SECONDS)
        if self._block_index is not None and index < self._block_index:
            return  # late sample for a block that is already closed
        if index != self._block_index:
            self._close_block()
            self._block_index = index
        if len(self._seconds) >= self._MAX_SAMPLES_PER_BLOCK:
            return
        self._seconds.append(epoch_seconds - index * BLOCK_SECONDS)
        self._acceleration.append((accel_x, accel_y, accel_z))
        if temperature_c is not None:
            self._temperatures.append(temperature_c)

    def status(self) -> dict[str, object]:
        detector = self.detector
        if detector.rate_deg_per_day is None:
            state = "COLLECTING"
        else:
            state = "CREEP_ALARM" if detector.alarm else "STABLE"
        return {
            "state": state,
            "tilt_rate_deg_per_day": detector.rate_deg_per_day,
            "step_count": len(detector.steps),
            "last_step_deg": detector.steps[-1][1] if detector.steps else None,
        }

    def _close_block(self) -> None:
        if self._seconds:
            block = reduce_block(
                self._block_index * BLOCK_SECONDS / 86_400.0,
                np.array(self._seconds),
                np.array(self._acceleration),
                float(np.median(self._temperatures)) if self._temperatures else None,
            )
            if block is not None:
                self.detector.add(block)
                if self.detector.just_evaluated:
                    self._save()
        self._seconds, self._acceleration, self._temperatures = [], [], []

    def _save(self) -> None:
        """Write history once an hour; a failure never stops detection."""
        if self.state_path is None:
            return
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            partial = self.state_path.with_suffix(".tmp")
            partial.write_text(json.dumps(self.detector.state()), encoding="utf-8")
            partial.replace(self.state_path)
        except OSError:
            _LOGGER.exception("Could not save %s", self.state_path)
