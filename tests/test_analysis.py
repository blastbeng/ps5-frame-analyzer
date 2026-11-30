import json
import math

import numpy as np
import pytest

from ps5_frame_analyzer.analysis import (
    STATE_LIVE,
    STATE_STARTING,
    STATE_STATIC,
    AnalyzerConfig,
    LiveFrameAnalyzer,
    public_metrics,
)
from ps5_frame_analyzer.sources import SyntheticGameFeed


def run_feed(analyzer: LiveFrameAnalyzer, feed: SyntheticGameFeed, frames: int, fps: float, offset: int = 0):
    for index in range(frames):
        analyzer.process(feed.frame(offset + index), timestamp=(offset + index) / fps)
    return public_metrics(analyzer.snapshot(timestamp=(offset + frames - 1) / fps))


def test_rejects_unsupported_shape():
    analyzer = LiveFrameAnalyzer()
    with pytest.raises(ValueError):
        analyzer.process(np.zeros((2, 2, 2, 2), dtype=np.uint8))


def test_first_frame_counts_as_change(bgra_frame):
    analyzer = LiveFrameAnalyzer()
    changed, _ = analyzer.process(bgra_frame(1), timestamp=0.0)
    assert changed is True
    assert analyzer.changes == 1


def test_identical_frames_are_not_changes(bgra_frame):
    analyzer = LiveFrameAnalyzer()
    frame = bgra_frame(1)
    analyzer.process(frame, timestamp=0.0)
    for step in range(1, 30):
        changed, _ = analyzer.process(frame, timestamp=step / 60.0)
        assert changed is False
    assert analyzer.changes == 1
    assert analyzer.repeated == 29


def test_outer_border_changes_are_ignored():
    frame = np.zeros((240, 320, 4), dtype=np.uint8)
    frame[..., 3] = 255
    analyzer = LiveFrameAnalyzer()
    analyzer.process(frame, timestamp=0.0)
    frame[:5, :, :3] = 255  # top 2% only, inside the excluded margin
    changed, _ = analyzer.process(frame, timestamp=1 / 60)
    assert changed is False


def test_center_change_is_detected():
    frame = np.zeros((240, 320, 4), dtype=np.uint8)
    frame[..., 3] = 255
    analyzer = LiveFrameAnalyzer()
    analyzer.process(frame, timestamp=0.0)
    frame[110:150, 140:190, :3] = 220
    changed, _ = analyzer.process(frame, timestamp=1 / 60)
    assert changed is True


def test_grayscale_frames_are_supported():
    frame = np.zeros((240, 320), dtype=np.uint8)
    analyzer = LiveFrameAnalyzer()
    analyzer.process(frame, timestamp=0.0)
    frame[100:140, 140:180] = 200
    changed, _ = analyzer.process(frame, timestamp=1 / 60)
    assert changed is True


def test_estimates_60fps():
    analyzer = LiveFrameAnalyzer()
    metrics = run_feed(analyzer, SyntheticGameFeed(width=480, height=270), 240, 60.0)
    assert metrics["state"] == STATE_LIVE
    assert metrics["fps"] == pytest.approx(60.0, abs=3.0)


def test_estimates_30fps():
    analyzer = LiveFrameAnalyzer()
    metrics = run_feed(analyzer, SyntheticGameFeed(width=480, height=270), 150, 30.0)
    assert metrics["fps"] == pytest.approx(30.0, abs=2.0)


def test_static_scene_keeps_last_estimate_and_clean_stats():
    """Regression: a frozen picture used to collapse every counter to zero."""
    feed = SyntheticGameFeed(width=480, height=270)
    analyzer = LiveFrameAnalyzer()
    run_feed(analyzer, feed, 180, 60.0)
    frozen = feed.frame(180)
    analyzer.process(frozen, timestamp=3.0)
    intervals_after_motion = len(analyzer.intervals)

    for step in range(1, 180):
        analyzer.process(frozen, timestamp=3.0 + step / 60.0)

    metrics = public_metrics(analyzer.snapshot(timestamp=6.0))
    assert metrics["state"] == STATE_STATIC
    assert metrics["fps"] == 0.0
    assert metrics["held_fps"] >= 55.0
    assert len(analyzer.intervals) == intervals_after_motion
    assert metrics["frame_time_max_ms"] < 50.0
    assert metrics["stutters"] == 0


def test_pause_is_not_recorded_as_frame_time():
    feed = SyntheticGameFeed(width=480, height=270)
    analyzer = LiveFrameAnalyzer()
    run_feed(analyzer, feed, 120, 60.0)
    frozen = feed.frame(120)
    for step in range(180):
        analyzer.process(frozen, timestamp=2.0 + step / 60.0)

    for index in range(120, 300):
        analyzer.process(feed.frame(index), timestamp=5.0 + (index - 120) / 60.0)

    metrics = public_metrics(analyzer.snapshot(timestamp=5.0 + 179 / 60.0))
    assert analyzer.segments >= 1
    assert metrics["frame_time_max_ms"] < 60.0
    assert metrics["stutters"] == 0
    assert metrics["fps"] >= 45.0


def test_delivery_rate_is_independent_of_picture_changes():
    analyzer = LiveFrameAnalyzer()
    frame = np.zeros((240, 320, 4), dtype=np.uint8)
    for step in range(120):
        analyzer.process(frame, timestamp=step / 60.0)
    metrics = public_metrics(analyzer.snapshot(timestamp=119 / 60.0))
    assert metrics["delivery_fps"] == pytest.approx(60.0, abs=1.0)
    assert metrics["state"] == STATE_STATIC


def test_starting_state_before_first_frame():
    analyzer = LiveFrameAnalyzer()
    metrics = public_metrics(analyzer.snapshot(timestamp=0.0))
    assert metrics["state"] == STATE_STARTING
    assert metrics["fps"] == 0.0


def test_sensitivity_is_clamped():
    analyzer = LiveFrameAnalyzer()
    analyzer.process(np.zeros((240, 320, 4), dtype=np.uint8), sensitivity=999, timestamp=0.0)
    assert analyzer.sensitivity == 64
    analyzer.process(np.zeros((240, 320, 4), dtype=np.uint8), sensitivity=-3, timestamp=0.1)
    assert analyzer.sensitivity == 1


def test_config_thresholds_are_used():
    analyzer = LiveFrameAnalyzer(12, config=AnalyzerConfig(changed_fraction=0.5, mean_delta=50.0))
    analyzer.process(np.zeros((240, 320, 4), dtype=np.uint8), timestamp=0.0)
    frame = np.zeros((240, 320, 4), dtype=np.uint8)
    frame[100:140, 140:180, :3] = 200
    changed, _ = analyzer.process(frame, timestamp=1 / 60)
    assert changed is False


def test_reset_starts_a_new_session():
    analyzer = LiveFrameAnalyzer()
    run_feed(analyzer, SyntheticGameFeed(width=480, height=270), 60, 60.0)
    assert analyzer.changes > 1
    analyzer.reset()
    assert analyzer.changes == 0
    assert analyzer.received == 0
    assert analyzer.held_fps == 0.0
    assert not analyzer.intervals


def test_public_metrics_are_json_serializable():
    analyzer = LiveFrameAnalyzer()
    metrics = run_feed(analyzer, SyntheticGameFeed(width=480, height=270), 30, 60.0)
    payload = json.dumps(public_metrics(metrics))
    assert "delivery_fps" in payload
    assert not any(math.isinf(value) for value in metrics.values() if isinstance(value, float))


def test_history_is_bounded():
    config = AnalyzerConfig(history_size=5, emit_interval=0.0)
    analyzer = LiveFrameAnalyzer(config=config)
    run_feed(analyzer, SyntheticGameFeed(width=320, height=180), 40, 60.0)
    metrics = analyzer.snapshot()
    assert len(metrics["fps_history"]) <= 5
    assert len(metrics["delivery_history"]) <= 5
