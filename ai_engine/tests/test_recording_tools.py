"""Recorder output can be replayed through the detector."""

from datetime import datetime, timedelta, timezone
import json

from ai_engine.evaluation.replay_recording import replay
from tools.record_node import record


def test_record_then_replay(tmp_path):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    lines = ["boot: ESP32-S3\n"] + [
        json.dumps({
            "timestamp": (start + timedelta(seconds=i)).isoformat(),
            "node_id": "N01", "zone_id": "Z01",
            "accel_x": 0.0, "accel_y": 0.0, "accel_z": 9.81,
            "tilt_x": 0.0, "tilt_y": 0.0, "vibration": 0,
            "temperature_c": 30.0,
        })
        for i in range(180)
    ]
    output = tmp_path / "run.csv"
    assert record(lines, output) == (180, 1)
    result = replay(output)["N01"]
    assert result["rows"] == 180
    assert result["state"] == "COLLECTING"
