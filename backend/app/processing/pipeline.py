"""
SUBSENSE — Unified Signal Processing & Feature Extraction Pipeline (Phases 5–13)

Pipeline flow per telemetry message:
  Raw Reading
  → Kalman Filter (denoises tilt angles, computes angular velocity)
  → Node Buffer (updates temporal window & baseline)
  → Feature Extractor (computes statistical, spectral & temporal features)
  → Ground Stability Fingerprint (multi-dimensional stability grading)
  → ML Anomaly Detection (Isolation Forest, or MockAnomalyDetector)
  → Event Classification (Random Forest, 50 Hz telemetry only)
  → Ground-motion monitor (slow tilt trend, shock and step handling)
  → Temporal Precursor Analysis (Phase 9)
  → Spatial Correlation Engine (Phase 10)
  → Risk Engine (Phase 11 — fused 0–100 risk score)
  → Alert Engine (Phases 12/13 — debounced incidents & broadcast)
  → Database Persistence (features, anomalies, risk, incidents)
  → Returns NodeStabilityResult for REST / WebSocket consumers
"""

from dataclasses import replace
import math
from pathlib import Path
import re
import threading
from typing import Optional
import structlog

from app.config import settings
from ai_engine.detection.ground_motion import NodeMonitor
from app.ingestion.schemas import TelemetryReading
from app.processing.filters import NodeTiltFilter
from app.processing.buffer import NodeBuffer, ProcessedSample
from app.processing.event_window import EventWindow
from app.processing.baseline import NodeBaselineTracker
from app.processing.extractor import FeatureExtractor
from app.processing.schemas import FeatureVector, NodeStabilityResult

logger = structlog.get_logger(__name__)

# The scoring stack costs far more than the 20 ms between samples at 50 Hz, so
# for each node it runs at most this often. Filtering, buffers, the event window
# and the ground-motion monitor still see every reading.
MIN_EVALUATION_INTERVAL_S = 0.5


class ProcessingPipeline:
    """
    Coordinates signal processing and feature extraction across all sensing nodes.
    Thread-safe for multi-threaded MQTT ingestion.
    """

    def __init__(
        self,
        window_size: int = settings.feature_window_size,
        q_angle: float = settings.kalman_q_angle,
        q_rate: float = settings.kalman_q_rate,
        r_measure: float = settings.kalman_r_measure,
        persist_to_db: bool = True,
        log_results: bool = True,
    ) -> None:
        self.window_size = window_size
        self.q_angle = q_angle
        self.q_rate = q_rate
        self.r_measure = r_measure
        self.persist_to_db = persist_to_db
        self.log_results = log_results

        self._lock = threading.Lock()
        self._filters: dict[str, NodeTiltFilter] = {}
        self._buffers: dict[str, NodeBuffer] = {}
        self._baselines: dict[str, NodeBaselineTracker] = {}
        self._event_windows: dict[str, EventWindow] = {}
        self._monitors: dict[str, NodeMonitor] = {}
        self._last_results: dict[str, NodeStabilityResult] = {}
        self._extractor = FeatureExtractor()

    def _get_or_create_node_state(
        self, node_id: str
    ) -> tuple[NodeTiltFilter, NodeBuffer, NodeBaselineTracker]:
        with self._lock:
            if node_id not in self._filters:
                self._filters[node_id] = NodeTiltFilter(
                    node_id=node_id,
                    q_angle=self.q_angle,
                    q_rate=self.q_rate,
                    r_measure=self.r_measure,
                )
            if node_id not in self._buffers:
                self._buffers[node_id] = NodeBuffer(
                    node_id=node_id,
                    max_size=self.window_size,
                )
            if node_id not in self._baselines:
                self._baselines[node_id] = NodeBaselineTracker(node_id=node_id)
            return self._filters[node_id], self._buffers[node_id], self._baselines[node_id]

    def process_readings(
        self, readings: list[TelemetryReading]
    ) -> Optional[NodeStabilityResult]:
        """Buffer a batch of readings and run inference once on its newest window."""
        if not readings:
            return None
        for reading in readings[:-1]:
            self.process_reading(reading, evaluate=False)
        return self.process_reading(readings[-1])

    def process_reading(
        self, reading: TelemetryReading, *, evaluate: bool = True
    ) -> Optional[NodeStabilityResult]:
        """
        Process a single validated sensor reading through the full intelligence stack.
        Returns None until the rolling window has enough samples.
        """
        tilt_filter, node_buffer, baseline_tracker = self._get_or_create_node_state(reading.node_id)

        # ── 1. Kalman Filtering ──────────────────────
        est_x, est_y = tilt_filter.filter_sample(
            raw_tilt_x=reading.tilt_x,
            raw_tilt_y=reading.tilt_y,
            timestamp=reading.timestamp,
        )

        tilt_mag = math.sqrt(est_x.angle**2 + est_y.angle**2)
        vib_norm = min(1.0, max(0.0, reading.vibration / 1023.0))

        sample = ProcessedSample(
            timestamp=reading.timestamp,
            raw_tilt_x=reading.tilt_x,
            raw_tilt_y=reading.tilt_y,
            tilt_x=est_x.angle,
            tilt_y=est_y.angle,
            rate_x=est_x.rate,
            rate_y=est_y.rate,
            tilt_magnitude=tilt_mag,
            vibration=reading.vibration,
            vibration_norm=vib_norm,
        )

        # ── 2. Buffer & Temporal State Update ────────
        node_buffer.add_sample(sample)
        with self._lock:
            event_window = self._event_windows.setdefault(reading.node_id, EventWindow())
            monitor = self._monitors.get(reading.node_id)
            if monitor is None:
                monitor = self._monitors[reading.node_id] = NodeMonitor(
                    state_path=self._state_path(reading.node_id)
                )
        was_alarming = monitor.detector.alarm
        monitor.add(
            reading.timestamp.timestamp(),
            reading.accel_x,
            reading.accel_y,
            reading.accel_z,
            reading.temperature_c,
        )
        if monitor.detector.alarm and not was_alarming:
            logger.warning(
                "tilt_creep_alarm",
                node_id=reading.node_id,
                tilt_rate_deg_per_day=monitor.detector.rate_deg_per_day,
            )
        event_window.add(
            reading.timestamp,
            reading.tilt_x,
            reading.tilt_y,
            reading.accel_x,
            reading.accel_y,
            reading.accel_z,
        )

        # ── 2b. Baseline Observation ─────────────────
        baseline_tracker.observe(
            tilt_x=est_x.angle,
            tilt_y=est_y.angle,
            vibration=float(reading.vibration),
        )

        if not evaluate:
            return None

        # Between full evaluations, repeat the last assessment with fresh labels.
        previous = self._last_results.get(reading.node_id)
        if previous is not None:
            elapsed = (reading.timestamp - previous.timestamp).total_seconds()
            unchanged = previous.ground_motion["state"] == monitor.status()["state"]
            if unchanged and 0.0 < elapsed < MIN_EVALUATION_INTERVAL_S:
                return replace(
                    previous,
                    alert=None,
                    classification=event_window.classify(),
                    ground_motion=monitor.status(),
                )

        # ── 3. Feature Extraction ────────────────────
        features = self._extractor.extract(
            node_buffer,
            baseline_tracker=baseline_tracker,
            zone_id=reading.zone_id,
        )
        if features is None:
            logger.debug(
                "buffering_insufficient_samples",
                node_id=reading.node_id,
                current_samples=node_buffer.size,
            )
            return None

        # ── 4. Ground Stability Fingerprint ──────────
        from app.processing.fingerprint import stability_engine
        fingerprint = stability_engine.compute_fingerprint(features)

        # ── 5. ML Anomaly Detection ──────────────────
        from app.ml.loader import get_detector
        detector = get_detector()
        anomaly_output = detector.predict(features.to_dict())

        # ── 5b. Event classification (does not feed the risk score) ──
        classification = event_window.classify()

        # ── 6. Temporal Precursor Analysis ───────────
        from app.intelligence.temporal import temporal_engine
        temporal_assessment = temporal_engine.analyze_node(features)

        # ── 7. Spatial Correlation Engine ────────────
        from app.intelligence.spatial import spatial_engine
        spatial_assessment = spatial_engine.update_node_state(
            node_id=reading.node_id,
            zone_id=reading.zone_id,
            timestamp=reading.timestamp,
            anomaly_score=anomaly_output["anomaly_score"],
            state=anomaly_output["state"],
            tilt_x=features.tilt_x,
            tilt_y=features.tilt_y,
            precursor_score=temporal_assessment.precursor_score,
        )

        # ── 8. Risk Engine ───────────────────────────
        from app.intelligence.risk_engine import risk_engine
        risk_assessment = risk_engine.evaluate_risk(
            node_id=reading.node_id,
            zone_id=reading.zone_id,
            timestamp=reading.timestamp,
            features=features,
            fingerprint=fingerprint,
            anomaly_output=anomaly_output,
            temporal=temporal_assessment,
            spatial=spatial_assessment,
        )

        # A sustained tilt trend raises the node to at least WARNING.
        ground_motion = monitor.status()
        if ground_motion["state"] == "CREEP_ALARM":
            risk_assessment.risk_score = max(risk_assessment.risk_score, 50.0)
            if risk_assessment.state == "SAFE":
                risk_assessment.state = "WARNING"
            risk_assessment.reasons.insert(
                0,
                "Sustained tilt trend of "
                f"{ground_motion['tilt_rate_deg_per_day']:.3f} deg/day "
                "(detector not yet validated on hardware)",
            )

        # ── 9. Alert Engine ──────────────────────────
        from app.intelligence.alerts import alert_engine
        alert_event = alert_engine.process_risk(
            risk=risk_assessment,
            affected_nodes=spatial_assessment.affected_neighbors or None,
            persist_to_db=self.persist_to_db,
        )

        # ── 10. Persist to Database ──────────────────
        if self.persist_to_db:
            from app.db.repositories.features import save_feature_safe
            from app.db.repositories.anomalies import save_anomaly_safe
            from app.db.repositories.risk import save_risk_safe
            save_feature_safe(features)
            save_anomaly_safe(reading.node_id, reading.timestamp, anomaly_output)
            save_risk_safe(
                node_id=reading.node_id,
                zone_id=reading.zone_id,
                timestamp=reading.timestamp,
                risk_score=risk_assessment.risk_score,
                state=risk_assessment.state,
                trend=risk_assessment.trend,
                reasons=risk_assessment.reasons,
            )

        if self.log_results:
            logger.info(
                "stability_inferred",
                node_id=features.node_id,
                anomaly_score=anomaly_output["anomaly_score"],
                state=anomaly_output["state"],
                event_class=classification["class_name"],
                stability_grade=fingerprint.stability_grade,
                precursor_stage=temporal_assessment.stage,
                spatial_scope=spatial_assessment.event_scope,
                risk_score=risk_assessment.risk_score,
                risk_state=risk_assessment.state,
                alert_fired=alert_event is not None,
            )

        result = NodeStabilityResult(
            node_id=reading.node_id,
            timestamp=reading.timestamp,
            features=features,
            fingerprint=fingerprint.to_dict(),
            anomaly=anomaly_output,
            temporal=temporal_assessment.to_dict(),
            spatial=spatial_assessment.to_dict(),
            risk=risk_assessment.to_dict(),
            alert=alert_event.to_dict() if alert_event else None,
            classification=classification,
            ground_motion=ground_motion,
        )
        self._last_results[reading.node_id] = result
        return result

    def _state_path(self, node_id: str) -> Optional[Path]:
        directory = settings.ground_motion_state_dir
        if not directory or not self.persist_to_db:
            return None
        if not re.fullmatch(r"[A-Z0-9_-]{1,20}", node_id):
            return None
        return Path(directory) / f"{node_id}.json"

    def tilt_changes(self) -> dict[str, tuple[float, float]]:
        """Tilt change in degrees since each node's first day of data."""
        with self._lock:
            monitors = dict(self._monitors)
        return {
            node_id: change
            for node_id, monitor in monitors.items()
            if (change := monitor.detector.tilt_change_deg) is not None
        }

    def ground_motion_status(self) -> dict[str, dict]:
        with self._lock:
            monitors = dict(self._monitors)
        return {node_id: monitor.status() for node_id, monitor in monitors.items()}

    def reset_node(self, node_id: str) -> None:
        """Reset filter, buffer, and baseline for a specific node (e.g. after maintenance)."""
        with self._lock:
            self._filters.pop(node_id, None)
            self._buffers.pop(node_id, None)
            self._baselines.pop(node_id, None)
            self._event_windows.pop(node_id, None)
            self._monitors.pop(node_id, None)
            self._last_results.pop(node_id, None)


# Shared global pipeline instance
pipeline = ProcessingPipeline()
