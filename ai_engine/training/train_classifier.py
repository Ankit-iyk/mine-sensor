"""Train the blast/subsidence classifier using clearly labeled simulated data."""

from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import accuracy_score

from ai_engine.features.signal_features import (
    extract_spectral_features,
    extract_temporal_features,
)
from ai_engine.models.blast_subsidence_classifier import (
    FEATURE_NAMES,
    BlastSubsidenceClassifier,
)

SAMPLE_RATE = 50.0
WINDOW_SIZE = 100
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "blast_subsidence_rf.joblib"


def _simulated_low_frequency_noise(
    rng: np.random.Generator, scale: float
) -> np.ndarray:
    noise = np.convolve(
        rng.normal(0.0, 1.0, WINDOW_SIZE),
        np.ones(9, dtype=float) / 9.0,
        mode="same",
    )
    standard_deviation = float(np.std(noise))
    if standard_deviation > 0.0:
        noise = noise * (scale / standard_deviation)
    return noise


def generate_synthetic_training_data(
    n_samples: int = 2000,
) -> tuple[pd.DataFrame, np.ndarray]:
    """Generate simulated normal, blast, and subsidence sensor windows."""
    if n_samples < 3:
        raise ValueError("n_samples must be at least 3 to include all classes")

    rng = np.random.default_rng(42)
    time = np.arange(WINDOW_SIZE, dtype=float) / SAMPLE_RATE
    labels = np.arange(n_samples, dtype=int) % 3
    rng.shuffle(labels)
    feature_rows: list[dict[str, float]] = []

    for label in labels:
        tilt_x = rng.normal(0.0, 0.01, WINDOW_SIZE)
        tilt_y = rng.normal(0.0, 0.01, WINDOW_SIZE)
        acceleration = _simulated_low_frequency_noise(rng, 0.02)
        vibration = acceleration + _simulated_low_frequency_noise(rng, 0.01)

        if label == 1:
            frequency = rng.uniform(8.5, 11.5)
            decay_rate = rng.uniform(3.5, 6.5)
            amplitude = rng.uniform(1.5, 2.5)
            transient = amplitude * np.exp(-decay_rate * time) * np.sin(
                2.0 * np.pi * frequency * time
            )
            broadband_burst = rng.normal(0.0, 0.25, WINDOW_SIZE)
            transient = transient + amplitude * np.exp(-decay_rate * time) * broadband_burst
            acceleration = acceleration + transient
            vibration = vibration + transient
        elif label == 2:
            drift_x = rng.uniform(0.2, 0.45)
            drift_y = rng.uniform(0.2, 0.45)
            tilt_x = tilt_x + drift_x * time
            tilt_y = tilt_y + drift_y * time

        spectral = extract_spectral_features(vibration, fs=SAMPLE_RATE)
        temporal = extract_temporal_features(tilt_x, tilt_y, acceleration)
        feature_rows.append({**spectral, **temporal})

    features = pd.DataFrame(feature_rows, columns=FEATURE_NAMES)
    return features, labels


def main() -> None:
    features, labels = generate_synthetic_training_data()
    classifier = BlastSubsidenceClassifier().fit(features, labels)
    accuracy = accuracy_score(labels, classifier.predict(features))
    classifier.save(MODEL_PATH)
    print(f"Training accuracy (simulated data): {accuracy:.4f}")
    print(f"Model saved: {MODEL_PATH}")


if __name__ == "__main__":
    main()
