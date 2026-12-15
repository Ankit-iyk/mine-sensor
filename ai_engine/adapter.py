"""
Adapter implementing the backend's AnomalyDetector interface (ml-contract),
wrapping the ai_engine Isolation Forest and backend deviation features.

The backend vibration fields are normalized to 0.0-1.0, matching the
calibrated simulator and model training data.
"""

import logging
from pathlib import Path
from typing import Any

import pandas as pd

from ai_engine.anomaly.isolation_forest import (
    DEFAULT_MODEL_PATH,
    load_model,
    score_sample,
)
from ai_engine.models.blast_subsidence_classifier import (
    FEATURE_NAMES,
    BlastSubsidenceClassifier,
)

try:
    from app.ml.interface import AnomalyDetector
except ModuleNotFoundError:
    class AnomalyDetector:
        """Fallback base for using ai_engine outside the backend package."""

        pass

# Backend-confirmed normalized vibration scale.
_VIBRATION_SCALE_FACTOR = 1.0
# Held-out normal data's 99th percentile deviation is about 0.107 degrees.
_DEVIATION_THRESHOLD = 0.11
_AMBIGUOUS_CONFIDENCE_THRESHOLD = 0.75
_CLASSIFIER_MODEL_PATH = (
    Path(__file__).resolve().parent / "models" / "blast_subsidence_rf.joblib"
)
_LOGGER = logging.getLogger(__name__)
_CLASS_NAMES: dict[int, str] = {
    0: "NORMAL",
    1: "BLAST_TRANSIENT",
    2: "SUBSIDENCE_PROGRESSIVE",
}
_MOCK_PREDICTION: dict[str, int | str | float] = {
    "class": 0,
    "class_name": "NORMAL",
    "confidence": 1.0,
    "mode": "mock",
}


class AIEngineDetector(AnomalyDetector):
    """Implements predict(features), load(path), and the version property."""

    def __init__(self):
        self._model = None
        self._version = "ai-engine-v1"
        self._classifier: BlastSubsidenceClassifier | None = None
        try:
            self._classifier = BlastSubsidenceClassifier.load(
                _CLASSIFIER_MODEL_PATH
            )
        except Exception as error:
            _LOGGER.warning(
                "Could not load blast/subsidence classifier at %s: %s",
                _CLASSIFIER_MODEL_PATH,
                error,
            )

    def load(self, path: str = DEFAULT_MODEL_PATH) -> None:
        self._model = load_model(path)

    @property
    def version(self) -> str:
        return self._version

    def predict(self, features: dict[str, Any]) -> dict[str, Any]:
        if self._model is None:
            return self._predict_blast_subsidence(features)

        return self._predict_legacy_anomaly(features)

    def classify(self, features: dict[str, Any]) -> dict[str, Any]:
        """Random Forest event class for one window of signal features.

        Unlike predict(), a missing or failing classifier is reported as
        UNAVAILABLE and never as a confident NORMAL.
        """
        result = (
            self._predict_blast_subsidence(features)
            if self._classifier is not None
            else _MOCK_PREDICTION
        )
        if result["mode"] != "model":
            return {
                "class": None,
                "class_name": "UNAVAILABLE",
                "confidence": None,
                "reason": "classifier_unavailable",
            }
        return dict(result)

    def _predict_blast_subsidence(
        self, features: dict[str, Any]
    ) -> dict[str, Any]:
        if self._classifier is None:
            return dict(_MOCK_PREDICTION)
        try:
            row = pd.DataFrame(
                [
                    {
                        name: features.get(name, 0.0)
                        for name in FEATURE_NAMES
                    }
                ],
                columns=FEATURE_NAMES,
            )
            probabilities = self._classifier.predict_proba(row)[0]
            pred_class = int(self._classifier.predict(row)[0])
            confidence = float(max(probabilities))
            return {
                "class": pred_class,
                "class_name": (
                    _CLASS_NAMES[pred_class]
                    if confidence >= _AMBIGUOUS_CONFIDENCE_THRESHOLD
                    else "AMBIGUOUS_REVIEW"
                ),
                "confidence": confidence,
                "mode": "model",
            }
        except Exception:
            _LOGGER.exception(
                "Blast/subsidence classifier prediction failed; using mock result"
            )
            return dict(_MOCK_PREDICTION)

    def _predict_legacy_anomaly(self, features: dict[str, Any]) -> dict[str, Any]:
        if self._model is None:
            raise RuntimeError("Model not loaded - call load() first")

        mapped = self._map_features(features)
        isolation_result = score_sample(self._model, mapped)

        tilt_deviation = features.get("tilt_deviation", 0.0)
        baseline_deviation = features.get("baseline_deviation", 0.0)

        anomaly_score = max(0.0, min(1.0, 0.5 - isolation_result["raw_score"]))

        if not isolation_result["is_anomalous"]:
            state = "NORMAL"
        elif tilt_deviation < _DEVIATION_THRESHOLD and baseline_deviation < _DEVIATION_THRESHOLD:
            state = "MICRO_ANOMALY"
        else:
            state = "ANOMALOUS"

        return {
            "anomaly_score": anomaly_score,
            "state": state,
            "model_version": self._version,
            "confidence": None,
            "raw_score": isolation_result["raw_score"],
            "detector_mode": "model",
        }

    def _map_features(self, backend_features: dict[str, Any]) -> dict[str, Any]:
        """Map backend FeatureVector fields into ai_engine FEATURE_COLUMNS."""
        scale = _VIBRATION_SCALE_FACTOR
        return {
            "tilt_magnitude": backend_features.get("tilt_magnitude", 0.0),
            "tilt_deviation": backend_features.get("tilt_deviation", 0.0),
            "tilt_rate": backend_features.get("tilt_rate", 0.0),
            "rolling_tilt_mean": backend_features.get("rolling_mean_tilt", 0.0),
            "rolling_tilt_std": backend_features.get("rolling_std_tilt", 0.0),
            "vibration_intensity": backend_features.get("vibration_intensity", 0.0) * scale,
            "vibration_event_count": backend_features.get("vibration_event_count", 0),
            "vibration_frequency": backend_features.get("vibration_frequency", 0.0),
            "rolling_vibration_mean": backend_features.get("rolling_mean_vib", 0.0) * scale,
            "rolling_vibration_std": backend_features.get("rolling_std_vib", 0.0) * scale,
            "trend_slope": backend_features.get("trend_slope", 0.0),
        }
