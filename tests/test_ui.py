import sys
import time

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ps5_frame_analyzer.analysis import STATE_LIVE, STATE_STATIC  # noqa: E402
from ps5_frame_analyzer.capture import DemoCaptureWorker, WgcCaptureWorker, create_worker  # noqa: E402


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([sys.argv[0], "-platform", "offscreen"])


def metrics(**overrides) -> dict:
    data = {
        "state": STATE_LIVE,
        "fps": 59.4,
        "held_fps": 59.4,
        "scene_age": 0.02,
        "delivery_fps": 60.0,
        "average_fps": 58.0,
        "frame_time_ms": 16.7,
        "low_1_percent": 55.0,
        "low_0_1_percent": 48.0,
        "repeat_percent": 1.0,
        "repeated": 4,
        "stutters": 1,
        "duration": 12.0,
        "fps_history": [58.0, 59.0, 59.4],
        "frame_time_history": [16.7, 16.7, 17.2],
        "delivery_history": [60.0, 60.0, 59.8],
    }
    data.update(overrides)
    return data


def test_static_scene_shows_held_fps(app):
    from ps5_frame_analyzer.ui import MainWindow

    window = MainWindow()
    window.show_metrics(metrics(state=STATE_STATIC, fps=0.0, held_fps=59.4, scene_age=3.2))
    assert window.fps.text() == "59.4"
    assert "IMMAGINE FERMA" in window.state_badge.text()
    assert "3.2" in window.status.text()
    window.close()


def test_live_scene_updates_cards(app):
    from ps5_frame_analyzer.ui import MainWindow

    window = MainWindow()
    window.show_metrics(metrics())
    assert window.fps.text() == "59.4"
    assert window.cards["delivery_fps"].value.text() == "60 frame/s"
    assert window.cards["stutters"].value.text() == "1"
    assert window.duration.text() == "Sessione: 00:12"
    window.close()


def test_preview_accepts_bgra_frame(app):
    from ps5_frame_analyzer.ui import MainWindow

    window = MainWindow()
    window.resize(900, 700)
    frame = np.zeros((180, 320, 4), dtype=np.uint8)
    frame[..., 2] = 200
    frame[..., 3] = 255
    window.show_frame(frame)
    assert window.preview.pixmap() is not None
    assert not window.preview.pixmap().isNull()
    window.close()


def test_csv_export_writes_session_rows(app, tmp_path, monkeypatch):
    from ps5_frame_analyzer import ui

    window = ui.MainWindow()
    window.show_metrics(metrics())
    window.show_metrics(metrics(state=STATE_STATIC, fps=0.0, held_fps=59.4))
    target = tmp_path / "session.csv"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args, **kwargs: (str(target), "CSV (*.csv)"))
    window.export_csv()
    content = target.read_text(encoding="utf-8").splitlines()
    assert content[0].startswith("timestamp,state,fps,held_fps")
    assert len(content) == 3
    window.close()


def test_worker_factory_targets_the_right_backend(app):
    assert isinstance(create_worker("demo", "Demo", 12), DemoCaptureWorker)
    assert isinstance(create_worker("window", "Chiaki-ng", 12), WgcCaptureWorker)


def test_demo_worker_emits_metrics(app):
    from ps5_frame_analyzer.capture import WorkerThread

    worker = DemoCaptureWorker(sensitivity=12, width=320, height=180)
    thread = WorkerThread(worker)
    received: list[dict] = []
    worker.metrics_ready.connect(received.append)
    thread.start()

    deadline = time.monotonic() + 2.0
    while time.monotonic() < deadline and len(received) < 3:
        app.processEvents()
        time.sleep(0.01)

    worker.stop()
    thread.quit()
    thread.wait(3000)

    assert received, "the demo worker did not emit metrics"
    assert max(item["delivery_fps"] for item in received) > 20.0


def test_demo_session_starts_stops_and_restarts(app):
    from ps5_frame_analyzer.ui import MainWindow

    window = MainWindow()
    for attempt in range(2):
        window.start_demo()
        assert window._capture_running, f"attempt {attempt}: capture did not start"
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline and not window._rows:
            app.processEvents()
            time.sleep(0.01)
        assert window._rows, f"attempt {attempt}: the demo session produced no samples"

        window.stop_capture()
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline and window._capture_running:
            app.processEvents()
            time.sleep(0.01)
        assert not window._capture_running, f"attempt {attempt}: the capture thread did not stop"
    window.close()
