"""Headless self-test: exercises the analyzer on synthetic frames.

Runs without Qt, a display, Windows or a console, so CI and a curious user can
validate the measurement pipeline on any machine:

    python -m ps5_frame_analyzer --self-test
    python -m ps5_frame_analyzer --self-test --verbose
"""
from __future__ import annotations

import json
import sys

import numpy as np

from ps5_frame_analyzer.analysis import LiveFrameAnalyzer, public_metrics
from ps5_frame_analyzer.sources import SyntheticGameFeed


def _result(name: str, ok: bool, detail: dict) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _capture_backend_check() -> dict:
    """Check the WGC backend imports, so a release build without it cannot pass."""
    if sys.platform != "win32":
        return _result("capture_backend_available", True, {"skipped": "piattaforma non Windows"})
    try:
        from windows_capture import WindowsCapture

        return _result("capture_backend_available", True, {"backend": WindowsCapture.__module__})
    except Exception as exc:  # pragma: no cover - exercises the packaged Windows build
        return _result("capture_backend_available", False, {"error": f"{type(exc).__name__}: {exc}"})


def _run_cadence(fps: float, seconds: float = 4.0) -> dict:
    feed = SyntheticGameFeed(fps=fps)
    analyzer = LiveFrameAnalyzer(12)
    frames = int(fps * seconds)
    for index in range(frames):
        analyzer.process(feed.frame(index), timestamp=index / fps)
    metrics = public_metrics(analyzer.snapshot(timestamp=(frames - 1) / fps))
    return metrics


def run_self_test(verbose: bool = False) -> int:
    checks: list[dict] = []

    # 1. A 60 fps feed must be estimated as ~60 distinct frames per second.
    metrics = _run_cadence(60.0)
    checks.append(
        _result(
            "cadence_60fps",
            50.0 <= metrics["fps"] <= 68.0 and metrics["state"] == "live",
            {"fps": round(metrics["fps"], 2), "state": metrics["state"]},
        )
    )

    # 2. A 30 fps feed must be estimated as ~30, not 60.
    metrics = _run_cadence(30.0)
    checks.append(
        _result(
            "cadence_30fps",
            24.0 <= metrics["fps"] <= 36.0,
            {"fps": round(metrics["fps"], 2), "state": metrics["state"]},
        )
    )

    # 3. A frozen picture keeps the last stable FPS and does not add frame times.
    feed = SyntheticGameFeed(fps=60.0)
    analyzer = LiveFrameAnalyzer(12)
    for index in range(120):
        analyzer.process(feed.frame(index), timestamp=index / 60.0)
    frozen = feed.frame(120)
    analyzer.process(frozen, timestamp=2.0)  # last moving frame -> frozen picture
    live_intervals = len(analyzer.intervals)
    for step in range(1, 120):
        analyzer.process(frozen, timestamp=2.0 + step / 60.0)
    metrics = public_metrics(analyzer.snapshot(timestamp=3.9))
    checks.append(
        _result(
            "static_scene_holds_fps",
            metrics["state"] == "static"
            and metrics["fps"] == 0.0
            and metrics["held_fps"] >= 50.0
            and len(analyzer.intervals) == live_intervals
            and metrics["frame_time_max_ms"] < 100.0,
            {
                "state": metrics["state"],
                "held_fps": round(metrics["held_fps"], 2),
                "frame_time_max_ms": round(metrics["frame_time_max_ms"], 2),
                "added_intervals": len(analyzer.intervals) - live_intervals,
            },
        )
    )

    # 4. Pauses never become frame times (regression: "%" counters collapsing).
    feed = SyntheticGameFeed(fps=60.0)
    analyzer = LiveFrameAnalyzer(12)
    for index in range(120):
        analyzer.process(feed.frame(index), timestamp=index / 60.0)
    frozen = feed.frame(120)
    for step in range(180):
        analyzer.process(frozen, timestamp=(120 + step) / 60.0)
    for index in range(120, 300):
        analyzer.process(feed.frame(index), timestamp=(300 + index - 120) / 60.0)
    metrics = public_metrics(analyzer.snapshot(timestamp=(300 + 180) / 60.0))
    checks.append(
        _result(
            "pause_is_not_a_frame_time",
            metrics["frame_time_max_ms"] < 60.0
            and metrics["stutters"] == 0
            and metrics["segments"] >= 1
            and metrics["fps"] >= 45.0,
            {
                "frame_time_max_ms": round(metrics["frame_time_max_ms"], 2),
                "stutters": metrics["stutters"],
                "segments": metrics["segments"],
                "fps": round(metrics["fps"], 2),
            },
        )
    )

    # 5. Capture throughput is reported even while the picture is frozen.
    checks.append(
        _result(
            "delivery_rate_reported",
            metrics["delivery_fps"] >= 45.0,
            {"delivery_fps": round(metrics["delivery_fps"], 2)},
        )
    )

    # 6. Compression-like speckle alone must not create visual changes.
    base = SyntheticGameFeed(fps=60.0).frame(0, motion=False)
    rng = np.random.default_rng(3)
    analyzer = LiveFrameAnalyzer(12)
    for step in range(150):
        noisy = base.astype(np.int16) + rng.integers(-6, 7, base.shape, dtype=np.int16)
        noisy[..., 3] = 255
        analyzer.process(np.clip(noisy, 0, 255).astype(np.uint8), timestamp=step / 60.0)
    metrics = public_metrics(analyzer.snapshot(timestamp=2.4))
    checks.append(
        _result(
            "compression_noise_ignored",
            analyzer.changes <= 1 and metrics["state"] == "static",
            {"changes": analyzer.changes, "state": metrics["state"]},
        )
    )

    # 7. Reset starts a clean session.
    analyzer.reset()
    checks.append(
        _result(
            "reset_clears_session",
            analyzer.changes == 0 and analyzer.received == 0 and analyzer.held_fps == 0.0,
            {"changes": analyzer.changes, "received": analyzer.received},
        )
    )

    # 8. The packaged EXE must be able to import the native capture backend,
    #    including its opencv dependency (windows_capture imports cv2 eagerly).
    checks.append(_capture_backend_check())

    ok = all(check["ok"] for check in checks)
    report = {"ok": ok, "checks": checks}

    if verbose:
        for check in checks:
            print(f"[{'ok' if check['ok'] else 'FAIL'}] {check['name']}: {json.dumps(check['detail'])}")
        print(json.dumps({"ok": ok}, indent=2))
    else:
        print(json.dumps(report, indent=2))
    return 0 if ok else 1


def main() -> int:
    verbose = "--verbose" in sys.argv
    return run_self_test(verbose=verbose)


if __name__ == "__main__":
    raise SystemExit(main())
