import numpy as np

from ai_engine.tracking.prediction import HORIZON_DAYS, futures, predict


def _history(depths):
    return [{"day": d, "depth_mm": float(w), "low_mm": w - 3.0, "high_mm": w + 3.0}
            for d, w in enumerate(depths)]


def test_needs_a_few_days_first():
    assert predict(_history([10, 12, 14]), 150) is None


def test_range_widens_and_never_goes_back_up_the_hill():
    paths = futures(_history([10 * d for d in range(10)]))
    assert np.all(np.diff(paths, axis=1) >= 0)
    width = np.quantile(paths, 0.9, axis=0) - np.quantile(paths, 0.1, axis=0)
    assert width[-1] > width[0] and len(width) == HORIZON_DAYS


def test_steady_sinking_is_expected_to_reach_the_levels():
    outlook = predict(_history([10 * d for d in range(10)]), 150)
    watch, warning, danger = outlook["levels"]
    assert watch["reached_day"] == 4 and warning["reached_day"] == 8
    # 90 mm today at 10 mm a day reaches 150 mm around day 15.
    assert danger["reached_day"] is None and 13 <= danger["likely_day"] <= 18
    assert danger["chance_3_days"] < danger["chance_10_days"]


def test_flat_ground_is_not_predicted_to_fail():
    outlook = predict(_history([40.0] * 10), 150)
    assert outlook["levels"][-1]["chance_10_days"] < 0.05
