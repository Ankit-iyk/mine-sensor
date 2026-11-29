"""Random-forest classifier for simulated blast and subsidence sensor windows."""

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.utils.validation import check_is_fitted

FEATURE_NAMES = (
    "dominant_freq",
    "spectral_centroid",
    "spectral_entropy",
    "tilt_drift_rate",
    "cumulative_tilt_drift",
    "accel_peak",
    "accel_rms",
)


class BlastSubsidenceClassifier:
    """Scale seven engineered features and classify normal, blast, or subsidence."""

    def __init__(self) -> None:
        self.scaler = StandardScaler()
        self.classifier = RandomForestClassifier(
            n_estimators=100,
            max_depth=10,
            class_weight="balanced",
            random_state=42,
        )

    @staticmethod
    def _feature_frame(features: pd.DataFrame) -> pd.DataFrame:
        frame = features.reindex(columns=FEATURE_NAMES, fill_value=0.0)
        return frame.astype(float)

    def fit(self, features: pd.DataFrame, labels: np.ndarray) -> "BlastSubsidenceClassifier":
        frame = self._feature_frame(features)
        labels = np.asarray(labels)
        if frame.empty:
            raise ValueError("Cannot fit on an empty feature dataset")
        if labels.ndim != 1 or labels.size != len(frame):
            raise ValueError("labels must be a one-dimensional array matching features")

        scaled_features = self.scaler.fit_transform(frame)
        self.classifier.fit(scaled_features, labels)
        return self

    def predict(self, features: pd.DataFrame) -> np.ndarray:
        frame = self._feature_frame(features)
        check_is_fitted(self.classifier)
        return self.classifier.predict(self.scaler.transform(frame))

    def predict_proba(self, features: pd.DataFrame) -> np.ndarray:
        frame = self._feature_frame(features)
        check_is_fitted(self.classifier)
        return self.classifier.predict_proba(self.scaler.transform(frame))

    def save(self, filepath: str | Path) -> None:
        check_is_fitted(self.classifier)
        output_path = Path(filepath)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, output_path)

    @classmethod
    def load(cls, filepath: str | Path) -> "BlastSubsidenceClassifier":
        model = joblib.load(filepath)
        if not isinstance(model, cls):
            raise TypeError(f"Expected {cls.__name__}, got {type(model).__name__}")
        return model
