"""Exercise the feature and classifier pipeline on a public seismic trace."""

from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from obspy import UTCDateTime
from obspy.clients.fdsn import Client

from ai_engine.features.signal_features import (
    extract_spectral_features,
    extract_temporal_features,
)
from ai_engine.models.blast_subsidence_classifier import (
    BlastSubsidenceClassifier,
)

SAMPLE_RATE = 50.0
WINDOW_SIZE = 100
GRAVITY_M_PER_S2 = 9.80665
EVENT_ID = "us7000ma74"
EVENT_ORIGIN = UTCDateTime("2024-04-05T14:23:20.045")
NETWORK = "LD"
STATION = "PAL"
LOCATION = ""
CHANNEL = "BHZ"
MODEL_PATH = (
    Path(__file__).resolve().parents[1]
    / "models"
    / "blast_subsidence_rf.joblib"
)
CLASS_NAMES = {
    0: "NORMAL",
    1: "BLAST_TRANSIENT",
    2: "SUBSIDENCE_PROGRESSIVE",
}


def _fetch_response_corrected_acceleration() -> np.ndarray:
    """Fetch the public trace and return response-corrected samples in g."""
    client = Client("EARTHSCOPE", timeout=60)
    start_time = EVENT_ORIGIN - 15
    end_time = EVENT_ORIGIN + 75
    stream = client.get_waveforms(
        NETWORK,
        STATION,
        LOCATION,
        CHANNEL,
        start_time,
        end_time,
    )
    if not stream:
        raise RuntimeError(
            f"No public waveform returned for {NETWORK}.{STATION}.{CHANNEL}"
        )

    inventory = client.get_stations(
        network=NETWORK,
        station=STATION,
        location=LOCATION,
        channel=CHANNEL,
        starttime=start_time,
        endtime=end_time,
        level="response",
    )
    trace = stream[0].copy()
    trace.detrend("linear")
    trace.taper(max_percentage=0.02)
    trace.remove_response(
        inventory=inventory,
        output="ACC",
        pre_filt=(0.05, 0.1, 15.0, 18.0),
        water_level=60,
    )
    trace.resample(SAMPLE_RATE)

    acceleration_g = np.asarray(trace.data, dtype=float) / GRAVITY_M_PER_S2
    if not np.all(np.isfinite(acceleration_g)):
        raise ValueError("Public waveform contains non-finite acceleration samples")
    if acceleration_g.size < WINDOW_SIZE:
        raise ValueError(
            f"Public trace has {acceleration_g.size} samples; "
            f"{WINDOW_SIZE} are required"
        )
    return acceleration_g


def _build_hybrid_features(acceleration_g: np.ndarray) -> dict[str, float]:
    """Combine the real acceleration trace with a synthetic zero-tilt window."""
    windows = sliding_window_view(acceleration_g, WINDOW_SIZE)
    window_rms = np.sqrt(np.mean(np.square(windows), axis=1))
    acceleration_window = windows[int(np.argmax(window_rms))]
    vibration_window = acceleration_window.copy()

    tilt_x = np.zeros(WINDOW_SIZE, dtype=float)
    tilt_y = np.zeros(WINDOW_SIZE, dtype=float)
    spectral = extract_spectral_features(
        vibration_window, fs=SAMPLE_RATE
    )
    temporal = extract_temporal_features(
        tilt_x,
        tilt_y,
        acceleration_window,
    )
    return {**spectral, **temporal}


def main() -> None:
    acceleration_g = _fetch_response_corrected_acceleration()
    features = _build_hybrid_features(acceleration_g)
    classifier = BlastSubsidenceClassifier.load(MODEL_PATH)
    feature_row = pd.DataFrame([features])
    probabilities = classifier.predict_proba(feature_row)[0]
    predicted_class = int(classifier.predict(feature_row)[0])
    class_index = list(classifier.classifier.classes_).index(predicted_class)
    confidence = float(probabilities[class_index])

    print(
        f"Public source: USGS event {EVENT_ID} (Tewksbury, New Jersey, "
        f"M4.8); EarthScope FDSN trace "
        f"{NETWORK}.{STATION}.{LOCATION}.{CHANNEL}"
    )
    print(
        "Input-processing check on public seismic trace: "
        f"Predicted Class = {CLASS_NAMES[predicted_class]}, "
        f"Confidence = {confidence:.1%}"
    )
    print(
        "Trace features: "
        f"dominant_freq={features['dominant_freq']:.2f} Hz, "
        f"spectral_centroid={features['spectral_centroid']:.2f} Hz, "
        f"spectral_entropy={features['spectral_entropy']:.3f}, "
        f"accel_peak={features['accel_peak']:.6f} g, "
        f"accel_rms={features['accel_rms']:.6f} g"
    )
    print(
        "The feature extractor ran on a real waveform. Its amplitude is below "
        "the sensor noise assumed in training, so the class is not evidence "
        "of detection ability."
    )
    print(
        "Scope: response-corrected public ground acceleration was converted "
        "to g and combined with synthetic zero-tilt values. This is an "
        "input-processing demonstration, not a held-out classifier evaluation "
        "or evidence of mine-blast classification performance."
    )


if __name__ == "__main__":
    main()
