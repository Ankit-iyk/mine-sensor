"""DB-free simulated sensor bridge using the production feature and risk pipeline."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import threading
from typing import Any

import numpy as np

from app.ml.loader import get_detector
from ai_engine.adapter import AIEngineDetector
from ai_engine.features.signal_features import (
    extract_spectral_features,
    extract_temporal_features,
)
from app.ingestion.schemas import TelemetryReading
from app.processing.pipeline import ProcessingPipeline

SAMPLE_RATE = 50.0
WINDOW_SIZE = 30
CLASSIFIER_WINDOW_SIZE = 100
SAMPLES_PER_POLL = 30
TRAJECTORY_SIZE = 30


@dataclass(frozen=True)
class VirtualMine:
    node_id: str
    mine_name: str
    mine_type: str
    latitude: float
    longitude: float
    scenario: str
    phase_offset: int = 0


VIRTUAL_MINES = (
    VirtualMine("SIM01", "Jharia", "Coal", 23.75, 86.41, "blast", 0),
    VirtualMine("SIM02", "Raniganj", "Coal", 23.66, 87.13, "subsidence"),
    VirtualMine("SIM03", "Gevra", "Coal", 22.32, 82.74, "normal"),
    VirtualMine("SIM04", "Talcher", "Coal", 20.86, 84.96, "blast", 20),
    VirtualMine("SIM05", "Ib Valley", "Coal", 21.45, 83.74, "ambiguous"),
    VirtualMine("SIM06", "Singrauli", "Coal", 24.19, 82.67, "subsidence"),
    VirtualMine("SIM07", "Neyveli", "Lignite", 11.48, 79.46, "normal"),
    VirtualMine("SIM08", "Bellary", "Iron ore", 15.15, 76.92, "subsidence"),
    VirtualMine("SIM09", "Hutti", "Gold", 15.42, 76.77, "blast", 40),
    VirtualMine("SIM10", "Kolar", "Gold", 13.13, 78.13, "normal"),
    VirtualMine("SIM11", "Rampura-Agucha", "Zinc-lead", 25.38, 74.48, "subsidence"),
    VirtualMine("SIM12", "Zawar", "Zinc-lead", 25.44, 73.97, "ambiguous"),
    VirtualMine("SIM13", "Kudremukh", "Iron ore", 13.44, 74.88, "normal"),
    VirtualMine("SIM14", "Aravalli limestone", "Limestone", 26.0, 74.0, "blast", 60),
)


@dataclass
class NodeSimulationState:
    pipeline: ProcessingPipeline
    samples_generated: int = 0
    latest_vibration: float = 0.0
    last_timestamp: datetime = field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    acceleration_noise: float = 0.0
    vibration_noise: float = 0.0
    tilt_x: deque[float] = field(
        default_factory=lambda: deque(maxlen=CLASSIFIER_WINDOW_SIZE)
    )
    tilt_y: deque[float] = field(
        default_factory=lambda: deque(maxlen=CLASSIFIER_WINDOW_SIZE)
    )
    acceleration: deque[float] = field(
        default_factory=lambda: deque(maxlen=CLASSIFIER_WINDOW_SIZE)
    )
    vibration_signal: deque[float] = field(
        default_factory=lambda: deque(maxlen=CLASSIFIER_WINDOW_SIZE)
    )
    trajectory: deque[dict[str, Any]] = field(
        default_factory=lambda: deque(maxlen=TRAJECTORY_SIZE)
    )
    latest: dict[str, Any] | None = None


class SimulationBridge:
    """Advance virtual sensors and evaluate each window without database writes."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._rng = np.random.default_rng(20261129)
        self._backend_detector = get_detector()
        self._classifier_detector = AIEngineDetector()
        self._states = {
            mine.node_id: NodeSimulationState(
                pipeline=ProcessingPipeline(
                    window_size=WINDOW_SIZE,
                    persist_to_db=False,
                    log_results=False,
                )
            )
            for mine in VIRTUAL_MINES
        }

    def get_nodes(self) -> list[dict[str, Any]]:
        with self._lock:
            return [self._advance(mine) for mine in VIRTUAL_MINES]

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        mine = next((item for item in VIRTUAL_MINES if item.node_id == node_id), None)
        if mine is None:
            return None
        with self._lock:
            return self._advance(mine)

    def _sample(self, mine: VirtualMine, state: NodeSimulationState) -> TelemetryReading:
        sample_index = state.samples_generated
        simulation_time = sample_index / SAMPLE_RATE
        noise_x = float(self._rng.normal(0.0, 0.01))
        noise_y = float(self._rng.normal(0.0, 0.01))

        drift_scale = {
            "normal": 0.0,
            "blast": 0.0,
            "subsidence": 0.32,
            "ambiguous": 0.025,
        }[mine.scenario]
        tilt_x = drift_scale * simulation_time + noise_x
        tilt_y = drift_scale * 0.72 * simulation_time + noise_y

        burst_phase = (
            (sample_index + mine.phase_offset) % SAMPLES_PER_POLL
        ) / SAMPLE_RATE
        if mine.scenario in ("blast", "ambiguous"):
            envelope = float(np.exp(-5.0 * burst_phase))
            burst_amplitude = (
                float(self._rng.uniform(1.7, 2.3))
                if mine.scenario == "blast"
                else 0.3
            )
            transient = burst_amplitude * envelope * np.sin(
                2.0 * np.pi * 10.0 * burst_phase
            )
            transient += (
                burst_amplitude
                * envelope
                * float(
                    self._rng.normal(
                        0.0,
                        0.22 if mine.scenario == "blast" else 0.08,
                    )
                )
            )
        else:
            transient = 0.0

        state.acceleration_noise = (
            0.85 * state.acceleration_noise
            + float(self._rng.normal(0.0, 0.01))
        )
        state.vibration_noise = (
            0.85 * state.vibration_noise
            + float(self._rng.normal(0.0, 0.005))
        )
        dynamic_acceleration = transient + state.acceleration_noise
        vibration_signal = (
            transient + state.acceleration_noise + state.vibration_noise
        )
        vibration_adc = int(
            np.clip(
                90.0 + 145.0 * abs(vibration_signal) + self._rng.normal(0.0, 3.0),
                0.0,
                1023.0,
            )
        )

        state.samples_generated += 1
        state.last_timestamp += timedelta(seconds=1.0 / SAMPLE_RATE)
        state.tilt_x.append(tilt_x)
        state.tilt_y.append(tilt_y)
        state.acceleration.append(dynamic_acceleration)
        state.vibration_signal.append(vibration_signal)
        state.latest_vibration = float(vibration_adc)

        return TelemetryReading(
            source="simulator",
            node_id=mine.node_id,
            zone_id=f"SIM_{mine.node_id[-2:]}",
            timestamp=state.last_timestamp,
            accel_x=dynamic_acceleration,
            accel_y=float(self._rng.normal(0.0, 0.02)),
            accel_z=9.81 + float(self._rng.normal(0.0, 0.01)),
            tilt_x=tilt_x,
            tilt_y=tilt_y,
            vibration=vibration_adc,
            scenario=mine.scenario,
        )

    def _advance(self, mine: VirtualMine) -> dict[str, Any]:
        state = self._states[mine.node_id]
        readings = [
            self._sample(mine, state)
            for _ in range(SAMPLES_PER_POLL)
        ]
        result = state.pipeline.process_readings(readings)

        if result is None:
            raise RuntimeError(
                f"Simulation pipeline did not produce features for {mine.node_id}"
            )

        spectral = extract_spectral_features(
            np.asarray(state.vibration_signal, dtype=float),
            fs=SAMPLE_RATE,
        )
        temporal = extract_temporal_features(
            np.asarray(state.tilt_x, dtype=float),
            np.asarray(state.tilt_y, dtype=float),
            np.asarray(state.acceleration, dtype=float),
        )
        classifier_features = {
            **result.features.to_dict(),
            **spectral,
            **temporal,
        }
        classification = self._classifier_detector.predict(classifier_features)
        risk = result.risk
        if risk is None:
            raise RuntimeError(f"Risk assessment missing for {mine.node_id}")

        state.trajectory.append(
            {
                "timestamp": result.timestamp.isoformat(),
                "risk_score": float(risk["risk_score"]),
                "risk_state": str(risk["state"]),
                "trend": str(risk["trend"]),
            }
        )
        snapshot = {
            "node_id": mine.node_id,
            "zone_id": f"SIM_{mine.node_id[-2:]}",
            "mine_name": mine.mine_name,
            "mine_type": mine.mine_type,
            "scenario": mine.scenario,
            "lat": mine.latitude,
            "lon": mine.longitude,
            "tilt_x_deg": float(result.features.tilt_x),
            "tilt_y_deg": float(result.features.tilt_y),
            "vibration": state.latest_vibration,
            "accel_peak": float(temporal["accel_peak"]),
            "anomaly_score": float(result.anomaly["anomaly_score"]),
            "ai_class": str(classification["class_name"]),
            "class_id": int(classification["class"]),
            "confidence": float(classification["confidence"]),
            "risk_score": float(risk["risk_score"]),
            "risk_state": str(risk["state"]),
            "trend": str(risk["trend"]),
            "precursor_stage": str((result.temporal or {}).get("stage", "NONE")),
            "last_updated": result.timestamp.isoformat(),
            "trajectory": list(state.trajectory),
        }
        state.latest = snapshot
        return snapshot


simulation_bridge = SimulationBridge()
