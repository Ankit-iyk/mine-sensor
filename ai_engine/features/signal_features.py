"""Temporal and spectral feature extraction for simulated sensor windows."""

import numpy as np


def extract_spectral_features(
    vibration_series: np.ndarray, fs: float = 50.0
) -> dict[str, float]:
    """Extract dominant frequency, spectral centroid, and normalized entropy."""
    if fs <= 0:
        raise ValueError("fs must be greater than zero")

    signal = np.asarray(vibration_series, dtype=float).reshape(-1)
    if signal.size == 0:
        return {
            "dominant_freq": 0.0,
            "spectral_centroid": 0.0,
            "spectral_entropy": 0.0,
        }
    if not np.all(np.isfinite(signal)):
        raise ValueError("vibration_series must contain only finite values")

    centered_signal = signal - np.mean(signal)
    magnitudes = np.abs(np.fft.rfft(centered_signal))
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / fs)
    if magnitudes.size > 1:
        magnitudes = magnitudes[1:]
        frequencies = frequencies[1:]
    else:
        magnitudes = np.empty(0, dtype=float)
        frequencies = np.empty(0, dtype=float)

    total_magnitude = float(np.sum(magnitudes))
    if total_magnitude == 0.0:
        return {
            "dominant_freq": 0.0,
            "spectral_centroid": 0.0,
            "spectral_entropy": 0.0,
        }

    probabilities = magnitudes / total_magnitude
    nonzero_probabilities = probabilities[probabilities > 0.0]
    entropy = -float(np.sum(nonzero_probabilities * np.log2(nonzero_probabilities)))
    max_entropy = float(np.log2(probabilities.size)) if probabilities.size > 1 else 0.0

    return {
        "dominant_freq": float(frequencies[int(np.argmax(magnitudes))]),
        "spectral_centroid": float(np.sum(frequencies * magnitudes) / total_magnitude),
        "spectral_entropy": entropy / max_entropy if max_entropy > 0.0 else 0.0,
    }


def extract_temporal_features(
    tilt_x: np.ndarray, tilt_y: np.ndarray, accel_mag: np.ndarray
) -> dict[str, float]:
    """Extract tilt-rate/path drift and acceleration amplitude features."""
    x_values = np.asarray(tilt_x, dtype=float).reshape(-1)
    y_values = np.asarray(tilt_y, dtype=float).reshape(-1)
    acceleration = np.asarray(accel_mag, dtype=float).reshape(-1)
    if x_values.size != y_values.size:
        raise ValueError("tilt_x and tilt_y must have the same number of samples")
    if not all(
        np.all(np.isfinite(values))
        for values in (x_values, y_values, acceleration)
    ):
        raise ValueError("sensor series must contain only finite values")

    if x_values.size > 1:
        sample_indices = np.arange(x_values.size, dtype=float)
        x_rate = float(np.polyfit(sample_indices, x_values, 1)[0])
        y_rate = float(np.polyfit(sample_indices, y_values, 1)[0])
        tilt_drift_rate = float(np.hypot(x_rate, y_rate))
        cumulative_tilt_drift = float(
            np.sum(np.hypot(np.diff(x_values), np.diff(y_values)))
        )
    else:
        tilt_drift_rate = 0.0
        cumulative_tilt_drift = 0.0

    if acceleration.size:
        accel_peak = float(np.max(np.abs(acceleration)))
        accel_rms = float(np.sqrt(np.mean(np.square(acceleration))))
    else:
        accel_peak = 0.0
        accel_rms = 0.0

    return {
        "tilt_drift_rate": tilt_drift_rate,
        "cumulative_tilt_drift": cumulative_tilt_drift,
        "accel_peak": accel_peak,
        "accel_rms": accel_rms,
    }
