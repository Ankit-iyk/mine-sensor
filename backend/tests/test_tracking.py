"""Ground tracking from the demo site, from real node tilt and over HTTP."""

import json
import math

import numpy as np
from fastapi.testclient import TestClient

from ai_engine.detection.ground_motion import BLOCKS_PER_DAY, Block, TiltTrendDetector
from ai_engine.tracking.trough import unit_gradient
from app.main import app
from app.services.tracking_service import DemoScenario, TrackingService


def test_demo_goes_from_quiet_to_located_sinking_with_a_forecast():
    demo = DemoScenario()
    assert demo.report(3)["state"] == "QUIET"
    report = demo.report(20)
    assert report["state"] == "SINKING"
    estimate = report["estimate"]
    assert math.dist((estimate["centre_x_m"], estimate["centre_y_m"]), (54, 31)) < 6
    assert report["forecast"]["rate_mm_per_day"] > 0
    assert report["forecast"]["days_to_limit"] is not None


def test_real_nodes_are_located_from_their_tilt(tmp_path):
    places = {f"N{i}": (x, y) for i, (x, y) in enumerate(
        (x, y) for x in (10, 40, 70) for y in (10, 40, 70))}
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps({
        "width_m": 80, "height_m": 80, "depth_limit_mm": 150,
        "nodes": {k: {"x": x, "y": y} for k, (x, y) in places.items()},
    }))
    service = TrackingService(str(layout))
    assert service.current({})["state"] == "COLLECTING"

    gradient = 120 * unit_gradient(
        np.array(list(places.values()), dtype=float),
        np.array([[25.0, 55.0]]), np.array([28.0]))[0]
    # A sensor's angle falls on the side that sinks.
    tilt = {name: tuple(-np.degrees(np.arctan(g / 1000.0)))
            for name, g in zip(places, gradient)}
    report = service.current(tilt)
    assert report["state"] == "CHECKING"  # not confirmed by one evaluation
    estimate = report["estimate"]
    assert math.dist((estimate["centre_x_m"], estimate["centre_y_m"]), (25, 55)) < 5


def test_detector_reports_change_since_its_first_day():
    detector = TiltTrendDetector()
    for minute in range(3 * BLOCKS_PER_DAY):
        day = minute / BLOCKS_PER_DAY
        detector.add(Block(day, 0.2 + (0.3 if day >= 1.5 else 0.0), -0.1, None, False))
        if day < 0.9:
            assert detector.tilt_change_deg is None
    change = detector.tilt_change_deg
    assert abs(change[0] - 0.3) < 1e-6 and abs(change[1]) < 1e-6
    restored = TiltTrendDetector()
    restored.restore(json.loads(json.dumps(detector.state())))
    assert restored.tilt_change_deg == change


def test_tracking_endpoint_marks_the_demo():
    body = TestClient(app).get("/api/tracking").json()
    assert body["source"] == "demo" and len(body["sensors"]) == 9


def test_a_posted_survey_replaces_the_demo_until_cleared():
    client = TestClient(app)
    spots = [{"id": f"S{i}", "x": x, "y": y, "slope_x": 0, "slope_y": 0}
             for i, (x, y) in enumerate((x, y) for x in (10, 50) for y in (10, 50))]
    posted = client.post("/api/tracking/survey", json={
        "width_cm": 60, "height_cm": 60, "simulated": True, "sensors": spots})
    assert posted.status_code == 200 and posted.json()["state"] == "QUIET"
    assert client.get("/api/tracking").json()["source"] == "survey-simulated"
    client.delete("/api/tracking/survey")
    assert client.get("/api/tracking").json()["source"] == "demo"
    too_big = {"width_cm": 500, "height_cm": 60, "sensors": spots}
    assert client.post("/api/tracking/survey", json=too_big).status_code == 422


def test_a_chosen_day_shows_the_timeline_and_outlook():
    body = TestClient(app).get("/api/tracking", params={"day": 24}).json()
    assert body["day"] == 24
    assert "Sinking confirmed" in [e["text"] for e in body["events"]]
    assert [level["name"] for level in body["prediction"]["levels"]] == [
        "Watch", "Warning", "Danger"]
    assert body["prediction"]["days"][0]["day"] == 25
    assert TestClient(app).get("/api/tracking", params={"day": 2}).json()["prediction"] is None
