"""Two-speed detector: shock handling, step removal and creep detection."""

import numpy as np

from ai_engine.detection.ground_motion import (
    BLOCKS_PER_DAY,
    Block,
    NodeMonitor,
    TiltTrendDetector,
    reduce_block,
)

G = 9.80665


def _samples(tilt_deg=1.0, rate_hz=50, seed=0):
    rng = np.random.default_rng(seed)
    seconds = np.arange(60 * rate_hz) / rate_hz
    angle = np.radians(tilt_deg)
    acceleration = np.tile(
        [G * np.sin(angle), 0.0, G * np.cos(angle)], (seconds.size, 1)
    )
    return seconds, acceleration + rng.normal(0, 0.02, acceleration.shape)


def test_shock_does_not_move_the_tilt_estimate():
    seconds, acceleration = _samples()
    burst = (seconds >= 10) & (seconds < 11)
    acceleration[burst, 0] += 8.0
    block = reduce_block(0.0, seconds, acceleration)
    assert block.shock
    assert abs(block.tilt_x - 1.0) < 0.02


def test_continuous_shaking_gives_no_block():
    seconds, acceleration = _samples()
    acceleration[:, 0] += 5.0 * np.sin(2 * np.pi * 7.3 * seconds)
    assert reduce_block(0.0, seconds, acceleration) is None


def _run(days=4, creep=0.0, step_at=None, step=0.0, temp_swing=6.0, seed=1):
    rng = np.random.default_rng(seed)
    detector = TiltTrendDetector()
    for i in range(days * BLOCKS_PER_DAY):
        t = i / BLOCKS_PER_DAY
        temperature = 28 + temp_swing * np.sin(2 * np.pi * t)
        tilt = 1.0 + 0.02 * (temperature - 28) + creep * t + rng.normal(0, 0.002)
        shock = step_at is not None and i == int(step_at * BLOCKS_PER_DAY)
        if step_at is not None and t >= step_at:
            tilt += step
        detector.add(Block(t, tilt, 1.0, temperature, shock))
    return detector


def test_daily_temperature_cycle_is_not_creep():
    detector = _run()
    assert not detector.alarm
    assert detector.rate_deg_per_day < 0.01


def test_creep_raises_an_alarm_with_the_right_rate():
    detector = _run(creep=0.1)
    assert detector.alarm
    assert abs(detector.rate_deg_per_day - 0.1) < 0.01


def test_step_at_a_shock_is_reported_and_is_not_creep():
    detector = _run(step_at=2.5, step=0.3)
    assert not detector.alarm
    assert len(detector.steps) == 1
    assert abs(detector.steps[0][1] - 0.3) < 0.02


def test_creep_is_still_seen_after_a_step():
    assert _run(creep=0.1, step_at=2.5, step=0.3).alarm


def test_monitor_reports_collecting_until_it_has_a_window():
    monitor = NodeMonitor()
    for second in range(180):
        monitor.add(float(second), 0.0, 0.0, G)
    assert monitor.status()["state"] == "COLLECTING"


def test_monitor_detects_creep_from_one_hz_telemetry():
    monitor = NodeMonitor(rate_threshold=0.05)
    rng = np.random.default_rng(3)
    for second in range(0, 3 * 86_400, 2):
        angle = np.radians(0.5 * second / 86_400)
        monitor.add(
            float(second),
            G * np.sin(angle) + rng.normal(0, 0.02),
            rng.normal(0, 0.02),
            G * np.cos(angle),
            28.0,
        )
    status = monitor.status()
    assert status["state"] == "CREEP_ALARM"
    assert abs(status["tilt_rate_deg_per_day"] - 0.5) < 0.05


def test_history_survives_a_restart(tmp_path):
    path = tmp_path / "N01.json"
    first = NodeMonitor(state_path=path)
    for second in range(0, 3 * 3600, 2):
        first.add(float(second), 0.0, 0.0, G, 28.0)
    assert path.is_file()
    restored = NodeMonitor(state_path=path)
    assert len(restored.detector.state()["window"]) >= 120


def test_creep_is_found_when_the_temperature_reading_lags():
    rng = np.random.default_rng(5)
    detector = TiltTrendDetector()
    for i in range(4 * BLOCKS_PER_DAY):
        t = i / BLOCKS_PER_DAY
        die = 28 + 8 * np.sin(2 * np.pi * t)
        reported = 28 + 8 * np.sin(2 * np.pi * (t - 1 / 24))
        tilt = 1.0 + 0.02 * (die - 28) + rng.normal(0, 0.002)
        detector.add(Block(t, tilt, 1.0, reported, False))
    assert not detector.alarm
    assert detector.rate_deg_per_day < 0.01
