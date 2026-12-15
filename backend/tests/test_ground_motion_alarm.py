"""A sustained tilt trend reaches the risk result and the status endpoint."""

from datetime import datetime, timezone

from fastapi.testclient import TestClient

from ai_engine.detection.ground_motion import NodeMonitor
from app.ingestion.schemas import TelemetryReading
from app.main import app
from app.processing.pipeline import ProcessingPipeline, pipeline


def _reading(node_id):
    return TelemetryReading(
        source="simulator", node_id=node_id, zone_id="Z01",
        timestamp=datetime.now(timezone.utc), accel_x=0.0, accel_y=0.0,
        accel_z=9.81, tilt_x=0.0, tilt_y=0.0, vibration=0,
    )


def test_creep_alarm_raises_risk_to_warning():
    own = ProcessingPipeline(window_size=10, persist_to_db=False, log_results=False)
    for _ in range(6):
        own.process_reading(_reading("GM1"))
    monitor: NodeMonitor = own._monitors["GM1"]
    monitor.detector.rate_deg_per_day = 0.4
    monitor.detector.alarm = True
    result = own.process_reading(_reading("GM1"))
    assert result.risk["state"] in ("WARNING", "DANGER")
    assert result.risk["risk_score"] >= 50.0
    assert "Sustained tilt trend" in result.risk["reasons"][0]


def test_status_endpoint_lists_nodes():
    pipeline.process_reading(_reading("GM2"), evaluate=False)
    body = TestClient(app).get("/api/ground-motion").json()
    assert body["GM2"]["state"] == "COLLECTING"
