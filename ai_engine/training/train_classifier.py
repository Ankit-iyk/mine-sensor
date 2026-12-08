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
ACCEL_NOISE_DENSITY_G_PER_SQRT_HZ = 0.0004
GYRO_NOISE_DENSITY_DPS_PER_SQRT_HZ = 0.005
# A small random-walk rate bias is a simulation assumption, not a calibrated
# MPU6050 specification.
GYRO_BIAS_RANDOM_WALK_DPS_PER_SQRT_SECOND = 0.0005
NYQUIST_FREQUENCY = SAMPLE_RATE / 2.0
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "blast_subsidence_rf.joblib"


def _simulated_accelerometer_noise(rng: np.random.Generator) -> np.ndarray:
    """Generate band-limited white noise from the stated density and sample rate."""
    bandwidth = NYQUIST_FREQUENCY
    noise_standard_deviation = (
        ACCEL_NOISE_DENSITY_G_PER_SQRT_HZ * np.sqrt(bandwidth)
    )
    return rng.normal(0.0, noise_standard_deviation, WINDOW_SIZE)


def _simulated_tilt_noise(rng: np.random.Generator) -> np.ndarray:
    """Integrate gyro white noise and a small assumed rate-bias random walk."""
    sample_interval = 1.0 / SAMPLE_RATE
    bandwidth = NYQUIST_FREQUENCY
    gyro_noise_standard_deviation = (
        GYRO_NOISE_DENSITY_DPS_PER_SQRT_HZ * np.sqrt(bandwidth)
    )
    gyro_white_noise = rng.normal(
        0.0, gyro_noise_standard_deviation, WINDOW_SIZE
    )
    bias_increments = rng.normal(
        0.0,
        GYRO_BIAS_RANDOM_WALK_DPS_PER_SQRT_SECOND
        * np.sqrt(sample_interval),
        WINDOW_SIZE,
    )
    gyro_bias = np.cumsum(bias_increments)
    return np.cumsum((gyro_white_noise + gyro_bias) * sample_interval)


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
        tilt_x = _simulated_tilt_noise(rng)
        tilt_y = _simulated_tilt_noise(rng)
        acceleration = _simulated_accelerometer_noise(rng)
        vibration = acceleration.copy()

        if label == 1:
            # At 50 Hz, frequencies above 25 Hz would alias; keep the simulated
            # transient inside the measurable band.
            frequency = rng.uniform(10.0, min(24.0, NYQUIST_FREQUENCY - 1.0))
            decay_rate = rng.uniform(3.5, 6.5)
            amplitude = rng.uniform(0.65, 1.2)
            transient = amplitude * np.exp(-decay_rate * time) * np.sin(
                2.0 * np.pi * frequency * time + rng.uniform(0.0, 2.0 * np.pi)
            )
            # This broadband component represents event energy, not sensor noise.
            broadband_burst = rng.normal(0.0, 0.15 * amplitude, WINDOW_SIZE)
            transient = transient + amplitude * np.exp(-decay_rate * time) * broadband_burst
            acceleration = acceleration + transient
            vibration = vibration + transient
        elif label == 2:
            drift_x = rng.uniform(0.05, 0.12)
            drift_y = rng.uniform(0.05, 0.12)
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
    baseline_predictions = np.where(
        (features["dominant_freq"] > 5.0) & (features["accel_peak"] > 0.5),
        1,
        np.where(features["cumulative_tilt_drift"] > 0.1, 2, 0),
    )
    baseline_accuracy = accuracy_score(labels, baseline_predictions)
    classifier.save(MODEL_PATH)
    print(f"Training accuracy (simulated data): {accuracy:.4f}")
    print(
        "Sensor noise calibration: "
        f"accelerometer={ACCEL_NOISE_DENSITY_G_PER_SQRT_HZ:.4f} g/sqrt(Hz) "
        f"(sampled std={ACCEL_NOISE_DENSITY_G_PER_SQRT_HZ * np.sqrt(NYQUIST_FREQUENCY):.4f} g), "
        f"gyroscope={GYRO_NOISE_DENSITY_DPS_PER_SQRT_HZ:.3f} deg/s/sqrt(Hz) "
        f"(sampled std={GYRO_NOISE_DENSITY_DPS_PER_SQRT_HZ * np.sqrt(NYQUIST_FREQUENCY):.4f} deg/s)"
    )
    print(
        f"Random Forest Accuracy: {accuracy:.2%} | "
        f"Simple Rule-Based Baseline Accuracy: {baseline_accuracy:.2%} "
        "(simulated training set)"
    )
    print(f"Model saved: {MODEL_PATH}")


if __name__ == "__main__":
    main()
