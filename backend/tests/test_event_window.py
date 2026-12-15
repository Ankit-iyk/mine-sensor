"""The Random Forest is applied to live telemetry only when its input matches."""

from datetime import datetime, timedelta, timezone

import numpy as np

from app.processing.event_window import EventWindow

START = datetime(2026, 1, 1, tzinfo=timezone.utc)
G = 9.80665


def _fill(window, *, rate_hz=50.0, count=100, burst_g=0.0, drift_deg_s=0.0):
    rng = np.random.default_rng(0)
    for index in range(count):
        seconds = index / rate_hz
        burst = burst_g * np.exp(-5 * seconds) * np.sin(2 * np.pi * 15 * seconds)
        tilt = drift_deg_s * seconds + rng.normal(0, 0.0003)
        window.add(
            START + timedelta(seconds=seconds),
            tilt,
            tilt,
            (burst + rng.normal(0, 0.002)) * G,
            rng.normal(0, 0.002) * G,
            (1 + rng.normal(0, 0.002)) * G,
        )


def _classify(**signal):
    window = EventWindow()
    _fill(window, **signal)
    return window.classify()


def test_classes_from_50_hz_telemetry():
    assert _classify()["class_name"] == "NORMAL"
    assert _classify(burst_g=0.9)["class_name"] == "BLAST_TRANSIENT"
    assert _classify(drift_deg_s=0.08)["class_name"] == "SUBSIDENCE_PROGRESSIVE"


def test_short_window_is_unavailable():
    result = _classify(count=99)
    assert result["class_name"] == "UNAVAILABLE"
    assert result["reason"] == "insufficient_samples"


def test_one_hz_telemetry_is_unavailable():
    result = _classify(rate_hz=1.0)
    assert result["class"] is None
    assert result["reason"] == "sample_rate_unsupported"


def test_gap_after_a_classification_discards_it():
    window = EventWindow()
    _fill(window)
    assert window.classify()["class_name"] == "NORMAL"
    window.add(START + timedelta(seconds=60), 0.0, 0.0, 0.0, 0.0, G)
    assert window.classify()["reason"] == "sample_rate_unsupported"
