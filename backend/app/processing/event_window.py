"""
Per-node high-rate window for the blast/subsidence Random Forest.

The classifier was trained on 2-second windows (100 samples at 50 Hz). Telemetry
that does not match that shape is reported as UNAVAILABLE rather than classified,
because spectral features computed at another sample rate are not comparable.
"""

from collections import deque
from datetime import datetime
from functools import lru_cache
from typing import Any

import numpy as np

from ai_engine.features.signal_features import (
    extract_spectral_features,
    extract_temporal_features,
)

SAMPLE_RATE_HZ = 50.0
WINDOW_SAMPLES = 100
RECLASSIFY_EVERY_SAMPLES = 25
_NOMINAL_INTERVAL_S = 1.0 / SAMPLE_RATE_HZ
_MIN_INTERVAL_S = 0.8 * _NOMINAL_INTERVAL_S
_MAX_INTERVAL_S = 1.2 * _NOMINAL_INTERVAL_S
_MAX_GAP_S = 2.5 * _NOMINAL_INTERVAL_S
_STANDARD_GRAVITY = 9.80665


@lru_cache(maxsize=1)
def _classifier():
    # Imported here: ai_engine.adapter imports app.ml, which imports this package.
    from ai_engine.adapter import AIEngineDetector

    return AIEngineDetector()


def _unavailable(reason: str) -> dict[str, Any]:
    return {
        "class": None,
        "class_name": "UNAVAILABLE",
        "confidence": None,
        "reason": reason,
    }


class EventWindow:
    """Rolling raw-signal window for one node."""

    def __init__(self) -> None:
        self._samples: deque[tuple[datetime, float, float, float, float, float]] = (
            deque(maxlen=WINDOW_SAMPLES)
        )
        self._since_classification = 0
        self._cached: dict[str, Any] | None = None

    def add(
        self,
        timestamp: datetime,
        tilt_x: float,
        tilt_y: float,
        accel_x: float,
        accel_y: float,
        accel_z: float,
    ) -> None:
        self._samples.append(
            (timestamp, tilt_x, tilt_y, accel_x, accel_y, accel_z)
        )
        self._since_classification += 1

    def classify(self) -> dict[str, Any]:
        """Classify the newest window, or say why it cannot be classified."""
        if len(self._samples) < WINDOW_SAMPLES:
            return _unavailable("insufficient_samples")

        times = [sample[0] for sample in self._samples]
        intervals = np.array(
            [(b - a).total_seconds() for a, b in zip(times, times[1:])]
        )
        if (
            not _MIN_INTERVAL_S <= float(np.median(intervals)) <= _MAX_INTERVAL_S
            or float(intervals.min()) <= 0.0
            or float(intervals.max()) > _MAX_GAP_S
        ):
            self._cached = None
            return _unavailable("sample_rate_unsupported")

        if (
            self._cached is None
            or self._since_classification >= RECLASSIFY_EVERY_SAMPLES
        ):
            features = self._features()
            self._cached = {
                **_classifier().classify(features),
                "accel_peak_g": features["accel_peak"],
            }
            self._since_classification = 0
        return dict(self._cached)

    def _features(self) -> dict[str, float]:
        values = np.array([sample[1:] for sample in self._samples], dtype=float)
        acceleration_g = values[:, 2:] / _STANDARD_GRAVITY
        # Remove gravity and mounting offset, then keep the most active axis.
        # Taking the vector magnitude instead would rectify the waveform.
        acceleration_g -= acceleration_g.mean(axis=0)
        signal = acceleration_g[:, int(np.argmax(acceleration_g.std(axis=0)))]
        return {
            **extract_spectral_features(signal, fs=SAMPLE_RATE_HZ),
            **extract_temporal_features(values[:, 0], values[:, 1], signal),
        }
