"""Visual frame-change estimator for a streamed video window.

The analyzer never reads engine telemetry: it compares downsampled luma images
coming from the capture backend and derives an estimate of how many *distinct
pictures* per second are actually shown. That is the right question for a
remote-play stream (Chiaki-ng or any other), where the console may render at
60 fps while the client displays fewer or repeated frames.

Two problems of a naive "diff every frame" implementation are handled here:

* a frozen picture makes every estimate drop to zero, polluting frame-time
  percentiles with a single multi-second interval;
* compression speckle looks like motion unless the change has both a minimum
  area and a minimum mean delta.

A long pause therefore starts a new *segment*: the interval that spans it is
never recorded as a frame time, the last stable FPS is kept for display and the
session statistics only describe active segments.
"""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np

STATE_STARTING = "starting"
STATE_LIVE = "live"
STATE_STATIC = "static"


@dataclass(frozen=True)
class AnalyzerConfig:
    """Tunables for the visual change detector."""

    sensitivity: int = 12
    # Share of sampled points that must change beyond ``sensitivity``.
    changed_fraction: float = 0.012
    # Mean luma delta required on top of the area check (compression guard).
    mean_delta: float = 1.5
    # Outer margin excluded from the ROI: window borders and HUD live there.
    roi_margin: float = 0.08
    # Source pixels covered by one signature cell: the grid is sampled every
    # ``sample_step // pre_scale`` pixels, so each cell averages a block of
    # ``sample_step`` pixels. Small moving objects shift a cell instead of being
    # lost by aliasing.
    sample_step: int = 8
    pre_scale: int = 2
    # Compare against a reference refreshed at least every N frames, so slow
    # pans accumulate into a detectable change instead of being filtered out.
    reference_frames: int = 8
    # Seconds without a visual change after which the scene is "static".
    static_after: float = 0.75
    # An interval longer than this is a pause, not a frame time.
    gap_reset: float = 1.0
    # Sliding window used for the live change rate.
    fps_window: float = 1.0
    emit_interval: float = 0.15
    history_size: int = 400


class LiveFrameAnalyzer:
    """Estimate distinct displayed frames from sampled luma images."""

    def __init__(
        self,
        sensitivity: int = 12,
        *,
        config: AnalyzerConfig | None = None,
        clock: Callable[[], float] | None = None,
    ):
        self.config = config or AnalyzerConfig()
        self.sensitivity = max(1, min(64, int(sensitivity)))
        self._clock = clock or time.monotonic
        self._max_intervals = 3600
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self) -> None:
        """Clear all session statistics and start a new measurement."""
        cfg = self.config
        self.started = self._clock()
        self.wall_started = datetime.now(UTC).astimezone().isoformat(timespec="seconds")
        self.previous: np.ndarray | None = None
        self.frames_since_reference = 0
        self.last_change: float | None = None
        self.last_emit = 0.0
        self.received = 0
        self.repeated = 0
        self.changes = 0
        self.segments = 0
        self.smoothed_fps = 0.0
        self.held_fps = 0.0
        self.intervals: deque[float] = deque(maxlen=self._max_intervals)
        self.change_times: deque[float] = deque()
        self.delivery_times: deque[float] = deque()
        self.fps_history: deque[float] = deque(maxlen=cfg.history_size)
        self.delivery_history: deque[float] = deque(maxlen=cfg.history_size)
        self.frame_time_history: deque[float] = deque(maxlen=cfg.history_size)

    # -------------------------------------------------------------- signatures
    @staticmethod
    def _signature(frame: np.ndarray, cfg: AnalyzerConfig | None = None) -> np.ndarray:
        """Return a block-averaged luma grid of the centered ROI (BGRA input).

        Every cell is the mean luma of a ``sample_step`` x ``sample_step``
        region, so a small moving object shifts a cell instead of slipping
        between sampled points (aliasing), and sensor/compression noise is
        averaged out.
        """
        cfg = cfg or AnalyzerConfig()
        array = np.asarray(frame)
        if array.ndim not in (2, 3):
            raise ValueError(f"Unsupported frame shape: {array.shape}")
        height, width = array.shape[:2]
        margin = cfg.roi_margin
        y0, y1 = int(height * margin), max(int(height * (1.0 - margin)), 1)
        x0, x1 = int(width * margin), max(int(width * (1.0 - margin)), 1)

        pre = max(1, int(cfg.pre_scale))
        roi = array[y0:y1:pre, x0:x1:pre]
        if roi.ndim == 2:
            luma = roi.astype(np.float32)
        else:
            blue = roi[..., 0].astype(np.uint16)
            green = roi[..., 1].astype(np.uint16)
            red = roi[..., 2].astype(np.uint16)
            luma = ((29 * blue + 150 * green + 77 * red) >> 8).astype(np.float32)

        cell = max(1, int(cfg.sample_step) // pre)
        rows, cols = luma.shape[0] // cell, luma.shape[1] // cell
        if rows < 2 or cols < 2:
            return luma
        trimmed = luma[: rows * cell, : cols * cell]
        blocks = trimmed.reshape(rows, cell, cols, cell).mean(axis=(1, 3), dtype=np.float32)
        return blocks

    # ------------------------------------------------------------------ update
    def process(
        self,
        frame: np.ndarray,
        sensitivity: int | None = None,
        timestamp: float | None = None,
    ) -> tuple[bool, dict | None]:
        """Analyze one captured frame.

        Returns ``(changed, metrics)`` where ``metrics`` is ``None`` when the
        report interval has not elapsed yet.
        """
        cfg = self.config
        now = self._clock() if timestamp is None else float(timestamp)
        self.received += 1
        if sensitivity is not None:
            self.sensitivity = max(1, min(64, int(sensitivity)))

        self.delivery_times.append(now)
        self._prune(self.delivery_times, now - cfg.fps_window)

        current = self._signature(frame, cfg)
        changed = False
        if self.previous is None or current.shape != self.previous.shape:
            changed = True
        else:
            delta = np.abs(current - self.previous)
            changed = (
                float(np.count_nonzero(delta >= self.sensitivity)) / delta.size >= cfg.changed_fraction
                and float(delta.mean()) >= cfg.mean_delta
            )

        self.frames_since_reference += 1
        if changed:
            if self.last_change is not None:
                interval = now - self.last_change
                if interval > 0:
                    if interval <= cfg.gap_reset:
                        self.intervals.append(interval)
                    else:
                        # A pause, not a frame time: open a new active segment.
                        self.segments += 1
            self.last_change = now
            self.change_times.append(now)
            self.changes += 1
            self.previous = current
            self.frames_since_reference = 0
        else:
            self.repeated += 1
            if self.previous is None or self.frames_since_reference >= cfg.reference_frames:
                # Limited drift keeps slow motion detectable without letting
                # compression noise accumulate into a false change forever.
                self.previous = current
                self.frames_since_reference = 0

        self._prune(self.change_times, now - cfg.fps_window)
        raw_fps = self._event_rate(self.change_times)
        if raw_fps > 0:
            self.smoothed_fps = raw_fps if self.smoothed_fps <= 0 else 0.6 * self.smoothed_fps + 0.4 * raw_fps

        if self.last_change is not None and now - self.last_change <= cfg.static_after and self.smoothed_fps > 0:
            self.held_fps = self.smoothed_fps

        if now - self.last_emit < cfg.emit_interval:
            return changed, None
        self.last_emit = now
        metrics = self._build_metrics(now)
        self.record_history(metrics)
        return changed, metrics

    def snapshot(self, timestamp: float | None = None) -> dict:
        """Report metrics without feeding a frame (used when the scene is idle)."""
        now = self._clock() if timestamp is None else float(timestamp)
        return self._build_metrics(now)

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _prune(times: deque[float], before: float) -> None:
        while times and times[0] < before:
            times.popleft()

    @staticmethod
    def _event_rate(times: deque[float]) -> float:
        if len(times) < 2:
            return 0.0
        span = times[-1] - times[0]
        if span <= 0:
            return 0.0
        return (len(times) - 1) / span

    def _build_metrics(self, now: float) -> dict:
        cfg = self.config
        elapsed = max(now - self.started, 1e-6)
        scene_age = now - self.last_change if self.last_change is not None else None
        if self.last_change is None:
            state = STATE_STARTING
        elif scene_age is not None and scene_age > cfg.static_after:
            state = STATE_STATIC
        else:
            state = STATE_LIVE
        fps = self.smoothed_fps if state == STATE_LIVE else 0.0

        delivery_fps = self._event_rate(self.delivery_times)
        intervals = np.asarray(self.intervals, dtype=np.float64)
        if intervals.size:
            frame_ms = intervals * 1000.0
            mean_ms = float(frame_ms.mean())
            median_ms = float(np.median(frame_ms))
            p99_ms = float(np.percentile(frame_ms, 99))
            p999_ms = float(np.percentile(frame_ms, 99.9))
            max_ms = float(frame_ms.max())
            stutter_limit = max(median_ms * 1.5, median_ms + 8.0)
            stutters = int(np.count_nonzero(frame_ms > stutter_limit))
            active_seconds = float(intervals.sum())
            average_fps = float(intervals.size) / active_seconds if active_seconds > 0 else 0.0
            last_frame_ms = float(frame_ms[-1])
        else:
            mean_ms = median_ms = p99_ms = p999_ms = max_ms = 0.0
            stutters = 0
            average_fps = 0.0
            last_frame_ms = 0.0
            active_seconds = 0.0

        return {
            "state": state,
            "fps": fps,
            "held_fps": self.held_fps,
            "scene_age": scene_age,
            "delivery_fps": delivery_fps,
            "average_fps": average_fps,
            "frame_time_ms": mean_ms,
            "frame_time_median_ms": median_ms,
            "frame_time_max_ms": max_ms,
            "low_1_percent": 1000.0 / p99_ms if p99_ms > 0 else 0.0,
            "low_0_1_percent": 1000.0 / p999_ms if p999_ms > 0 else 0.0,
            "changes": self.changes,
            "repeated": self.repeated,
            "received": self.received,
            "repeat_percent": self.repeated * 100.0 / self.received if self.received else 0.0,
            "stutters": stutters,
            "segments": self.segments,
            "active_ratio": min(1.0, active_seconds / elapsed) if elapsed > 0 else 0.0,
            "duration": elapsed,
            "sensitivity": self.sensitivity,
            "fps_history": list(self.fps_history),
            "delivery_history": list(self.delivery_history),
            "frame_time_history": list(self.frame_time_history),
            "started_at": self.wall_started,
            "_last_frame_ms": last_frame_ms,
        }

    def record_history(self, metrics: dict) -> None:
        """Store chart samples for an emitted report."""
        self.fps_history.append(metrics["fps"])
        self.delivery_history.append(metrics["delivery_fps"])
        self.frame_time_history.append(metrics.get("_last_frame_ms", 0.0))


def public_metrics(metrics: dict) -> dict:
    """Strip internal keys so the report can be serialized as JSON."""
    return {key: value for key, value in metrics.items() if not key.startswith("_")}


__all__ = [
    "AnalyzerConfig",
    "LiveFrameAnalyzer",
    "STATE_LIVE",
    "STATE_STARTING",
    "STATE_STATIC",
    "public_metrics",
]
