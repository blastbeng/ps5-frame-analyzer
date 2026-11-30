"""Capture backends.

* :class:`WgcCaptureWorker` captures a visible window with Windows Graphics
  Capture (Windows 11 only, via ``windows-capture``).
* :class:`DemoCaptureWorker` replays the synthetic feed so the whole pipeline
  can be exercised on any OS, without a console or a stream.

Both workers run in their own ``QThread``; frames are analyzed inside the
capture callback because the native buffer is only valid while the callback
runs.
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, QThread, Signal, Slot

from ps5_frame_analyzer.analysis import LiveFrameAnalyzer
from ps5_frame_analyzer.sources import SyntheticGameFeed

log = logging.getLogger(__name__)

PREVIEW_INTERVAL = 0.08


class CaptureWorker(QObject):
    """Common signal surface for every capture backend."""

    frame_ready = Signal(object)
    metrics_ready = Signal(object)
    status = Signal(str)
    failed = Signal(str)
    finished = Signal()

    def __init__(self, window_title: str = "", sensitivity: int = 12):
        super().__init__()
        self.window_title = window_title
        self.sensitivity = int(sensitivity)
        self._stop_requested = threading.Event()
        self._control = None
        self._control_lock = threading.Lock()

    @property
    def stop_requested(self) -> bool:
        return self._stop_requested.is_set()

    def _set_control(self, control) -> None:
        with self._control_lock:
            self._control = control

    @Slot()
    def run(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    @Slot()
    def stop(self) -> None:
        """Ask the backend to stop. Safe to call from the GUI thread."""
        self._stop_requested.set()
        with self._control_lock:
            control = self._control
        if control is not None:
            try:
                control.stop()
            except Exception:
                log.exception("Error stopping the capture session")


class WgcCaptureWorker(CaptureWorker):
    """Windows Graphics Capture adapter for a single window."""

    def run(self) -> None:
        try:
            from windows_capture import WindowsCapture
        except ImportError as exc:
            log.exception("windows-capture is not available")
            self.failed.emit(
                "windows-capture non è installato o non è supportato su questo sistema. "
                "Usa Windows 11 x64 con `pip install windows-capture`, oppure avvia la modalità demo."
            )
            log.debug("Import error: %s", exc)
            self.finished.emit()
            return

        try:
            capture = WindowsCapture(
                cursor_capture=None,
                draw_border=None,
                monitor_index=None,
                window_name=self.window_title,
            )
            analyzer = LiveFrameAnalyzer(self.sensitivity)
            last_preview = 0.0

            @capture.event
            def on_frame_arrived(frame, control) -> None:
                nonlocal last_preview
                self._set_control(control)
                if self._stop_requested.is_set():
                    control.stop()
                    return
                try:
                    # Copy now: the mapped native buffer expires when the
                    # callback returns.
                    pixels = np.ascontiguousarray(frame.frame_buffer.copy())
                    _, metrics = analyzer.process(pixels, self.sensitivity)
                    now = time.monotonic()
                    if now - last_preview >= PREVIEW_INTERVAL:
                        self.frame_ready.emit(pixels)
                        last_preview = now
                    if metrics is not None:
                        self.metrics_ready.emit(metrics)
                except Exception:
                    log.exception("Could not analyze the captured frame")

            @capture.event
            def on_closed() -> None:
                self.status.emit("La finestra acquisita è stata chiusa.")

            self.status.emit("Acquisizione Windows Graphics Capture avviata.")
            capture.start()
        except Exception as exc:
            log.exception("Window capture failed")
            self.failed.emit(f"Acquisizione non riuscita: {exc}")
        finally:
            self.finished.emit()


class DemoCaptureWorker(CaptureWorker):
    """Replay the synthetic feed as if it were a 60 fps remote-play stream."""

    def __init__(self, sensitivity: int = 12, fps: float = 60.0, width: int = 960, height: int = 540):
        super().__init__("Demo", sensitivity)
        self.fps = float(fps)
        self.width = int(width)
        self.height = int(height)

    def run(self) -> None:
        analyzer = LiveFrameAnalyzer(self.sensitivity)
        feed = SyntheticGameFeed(self.width, self.height, fps=self.fps)
        frame_interval = 1.0 / self.fps
        cycle = int(self.fps * 20)  # 16 s of motion, 4 s of frozen picture
        still_after = int(self.fps * 16)
        self.status.emit("Feed demo sintetico avviato: nessuna PS5 o finestra richiesta.")
        index = 0
        frozen_index = 0
        deadline = time.monotonic()
        last_preview = 0.0
        try:
            while not self._stop_requested.is_set():
                if index % cycle >= still_after:
                    image = feed.frame(frozen_index)
                else:
                    image = feed.frame(index)
                    frozen_index = index
                index += 1

                _, metrics = analyzer.process(image, self.sensitivity)
                now = time.monotonic()
                if now - last_preview >= PREVIEW_INTERVAL:
                    self.frame_ready.emit(image)
                    last_preview = now
                if metrics is not None:
                    self.metrics_ready.emit(metrics)

                delay = frame_interval
                if index % int(self.fps * 8) == 0:
                    delay += 3 * frame_interval  # a visible hitch every 8 s
                deadline += delay
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    self._stop_requested.wait(remaining)
                else:
                    deadline = time.monotonic()
        except Exception as exc:
            log.exception("Demo feed failed")
            self.failed.emit(f"Feed demo non riuscito: {exc}")
        finally:
            self.finished.emit()


class WorkerThread(QThread):
    """Thread that executes a :class:`CaptureWorker` loop.

    Connecting ``QThread.started`` to a Python method is not reliable: depending
    on how PySide resolves the receiver, the connection can be delivered to the
    GUI thread, which then blocks inside the capture loop. Overriding ``run``
    guarantees the loop executes on the worker thread.
    """

    def __init__(self, worker: CaptureWorker, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.worker = worker
        worker.moveToThread(self)

    def run(self) -> None:  # pragma: no cover - exercised through the GUI
        try:
            self.worker.run()
        except Exception:
            log.exception("Capture worker crashed")
            self.worker.failed.emit("Il thread di acquisizione si è interrotto in modo imprevisto.")


def create_worker(source: str, window_title: str, sensitivity: int) -> CaptureWorker:
    """Build the worker for a source id: ``"demo"`` or ``"window"``."""
    if source == "demo":
        return DemoCaptureWorker(sensitivity=sensitivity)
    return WgcCaptureWorker(window_title, sensitivity)


__all__ = [
    "CaptureWorker",
    "DemoCaptureWorker",
    "WgcCaptureWorker",
    "WorkerThread",
    "create_worker",
]
