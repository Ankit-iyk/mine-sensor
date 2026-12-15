"""At 50 Hz the full scoring stack runs twice a second, not on every sample."""

from datetime import datetime, timedelta, timezone

from app.ingestion.schemas import TelemetryReading
from app.processing.pipeline import ProcessingPipeline


def test_high_rate_readings_reuse_the_last_assessment(monkeypatch):
    from app.ml import loader

    calls = []

    class Detector:
        def predict(self, features):
            calls.append(1)
            return {"anomaly_score": 0.1, "state": "NORMAL"}

    monkeypatch.setattr(loader, "get_detector", lambda: Detector())
    pipeline = ProcessingPipeline(persist_to_db=False, log_results=False)
    start = datetime.now(timezone.utc)
    for index in range(250):  # five seconds at 50 Hz
        result = pipeline.process_reading(TelemetryReading(
            source="simulator", node_id="HR1", zone_id="Z01",
            timestamp=start + timedelta(seconds=index / 50),
            accel_x=0.0, accel_y=0.0, accel_z=9.81,
            tilt_x=0.0, tilt_y=0.0, vibration=0,
        ))
    assert len(calls) <= 11
    assert result.classification["class_name"] == "NORMAL"
