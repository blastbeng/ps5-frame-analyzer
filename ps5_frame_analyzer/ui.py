"""Live preview and visual frame-pacing dashboard."""
from __future__ import annotations

import argparse
import csv
import logging
import os
import sys
import tempfile
import time
from datetime import datetime

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QThread, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ps5_frame_analyzer.analysis import STATE_LIVE, STATE_STATIC
from ps5_frame_analyzer.capture import WorkerThread, create_worker
from ps5_frame_analyzer.windows import list_windows

log = logging.getLogger(__name__)

APP_TITLE = "PS5 Frame Analyzer"
COLOR_OK = "#65e0b2"
COLOR_WARN = "#ffb86b"
COLOR_IDLE = "#8995a8"


def default_log_path() -> str:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    for candidate in (base, tempfile.gettempdir()):
        folder = os.path.join(candidate, "PS5FrameAnalyzer")
        try:
            os.makedirs(folder, exist_ok=True)
        except OSError:
            continue
        return os.path.join(folder, "ps5-frame-analyzer.log")
    return os.path.join(tempfile.gettempdir(), "ps5-frame-analyzer.log")


class MetricCard(QWidget):
    def __init__(self, title: str, value: str = "—"):
        super().__init__()
        self.setStyleSheet("background:#182230;border:1px solid #28384d;border-radius:9px")
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 10)
        self.title = QLabel(title)
        self.title.setStyleSheet("color:#9aa8bb;border:0;font-size:12px")
        self.value = QLabel(value)
        self.value.setStyleSheet("color:#e8edf5;border:0;font-size:21px;font-weight:600")
        box.addWidget(self.title)
        box.addWidget(self.value)

    def set_value(self, value: str):
        self.value.setText(value)


class HistoryChart(QWidget):
    def __init__(self, title: str, color: str, unit: str):
        super().__init__()
        self.title, self.color, self.unit = title, QColor(color), unit
        self.values: list[float] = []
        self.setMinimumHeight(140)
        self.setStyleSheet("background:#101722;border:1px solid #28384d;border-radius:8px")

    def set_values(self, values: list[float]):
        self.values = [float(v) for v in values][-240:]
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#aab6c8"))
        p.drawText(12, 22, self.title)
        p.setPen(QColor("#526174"))
        area = QRectF(40, 34, max(1, self.width() - 54), max(1, self.height() - 52))
        for row in range(1, 4):
            y = area.top() + area.height() * row / 4
            p.drawLine(QPointF(area.left(), y), QPointF(area.right(), y))
        if len(self.values) >= 2:
            top = max(self.values) * 1.08 or 1.0
            points = [
                QPointF(
                    area.left() + i * area.width() / (len(self.values) - 1),
                    area.bottom() - max(0.0, value) / top * area.height(),
                )
                for i, value in enumerate(self.values)
            ]
            p.setPen(QPen(self.color, 2))
            for first, second in zip(points, points[1:], strict=False):
                p.drawLine(first, second)
            p.setPen(QColor("#77869a"))
            p.setFont(QFont("Segoe UI", 8))
            p.drawText(8, int(area.top() + 10), f"{top:.0f} {self.unit}")
        else:
            p.setPen(QColor("#77869a"))
            p.drawText(area, Qt.AlignmentFlag.AlignCenter, "In attesa dei fotogrammi…")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_TITLE} — Chiaki-ng")
        self.resize(1180, 940)
        self._thread: QThread | None = None
        self._worker = None
        self._capture_running = False
        self._last_metrics_arrival: float | None = None
        self._rows: list[dict] = []

        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.windows = QComboBox()
        self.refresh_button = QPushButton("Aggiorna finestre")
        self.start_button = QPushButton("Avvia monitor")
        self.demo_button = QPushButton("Demo")
        self.demo_button.setToolTip("Avvia un feed sintetico: nessuna PS5, nessuna finestra, nessuna scheda di acquisizione.")
        self.stop_button = QPushButton("Stop")
        self.stop_button.setEnabled(False)
        top.addWidget(QLabel("Finestra Chiaki-ng"))
        top.addWidget(self.windows, 1)
        top.addWidget(self.refresh_button)
        top.addWidget(self.start_button)
        top.addWidget(self.demo_button)
        top.addWidget(self.stop_button)
        layout.addLayout(top)

        hero_row = QHBoxLayout()
        hero = QWidget()
        hero.setStyleSheet("background:#182230;border:1px solid #28384d;border-radius:9px")
        hero_box = QVBoxLayout(hero)
        hero_box.setSpacing(2)
        self.state_badge = QLabel("IN ATTESA")
        self.state_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_badge.setStyleSheet(
            "color:#8995a8;border:0;font-size:11px;font-weight:600;letter-spacing:1px"
        )
        self.fps = QLabel("—")
        self.fps.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fps.setStyleSheet(f"color:{COLOR_IDLE};border:0;font-size:52px;font-weight:700")
        self.fps_caption = QLabel("FPS VISUALI STIMATI")
        self.fps_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.fps_caption.setStyleSheet("color:#aab6c8;border:0;font-size:12px")
        hero_box.addWidget(self.state_badge)
        hero_box.addWidget(self.fps)
        hero_box.addWidget(self.fps_caption)
        hero_row.addWidget(hero, 2)

        self.cards = {
            "average_fps": MetricCard("Media cambiamenti/s"),
            "low_1_percent": MetricCard("1% low stimati"),
            "low_0_1_percent": MetricCard("0,1% low stimati"),
            "frame_time_ms": MetricCard("Frame time medio"),
            "delivery_fps": MetricCard("Acquisizione"),
            "repeat_percent": MetricCard("Frame invariati"),
            "stutters": MetricCard("Stutter stimati"),
        }
        for key in ("average_fps", "low_1_percent", "low_0_1_percent"):
            hero_row.addWidget(self.cards[key], 1)
        layout.addLayout(hero_row)

        second_row = QHBoxLayout()
        for key in ("frame_time_ms", "delivery_fps", "repeat_percent", "stutters"):
            second_row.addWidget(self.cards[key], 1)
        layout.addLayout(second_row)

        controls = QHBoxLayout()
        controls.addWidget(QLabel("Filtro rumore (più alto = meno sensibile)"))
        self.sensitivity = QSlider(Qt.Orientation.Horizontal)
        self.sensitivity.setRange(4, 16)
        self.sensitivity.setValue(12)
        self.sensitivity.setFixedWidth(180)
        controls.addWidget(self.sensitivity)
        self.sensitivity_value = QLabel("12 / 16")
        controls.addWidget(self.sensitivity_value)
        controls.addSpacing(20)
        self.export_button = QPushButton("Esporta CSV")
        self.export_button.setEnabled(False)
        controls.addWidget(self.export_button)
        controls.addStretch(1)
        self.duration = QLabel("Sessione: 00:00")
        controls.addWidget(self.duration)
        layout.addLayout(controls)

        self.preview = QLabel("Apri Chiaki-ng, connettiti alla PS5, seleziona la finestra e avvia il monitor — oppure premi Demo")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(270)
        self.preview.setStyleSheet("background:#090d14;border:1px solid #253044;border-radius:10px;color:#8995a8")
        layout.addWidget(self.preview, 2)

        charts = QHBoxLayout()
        self.fps_chart = HistoryChart("FPS visuali nel tempo", COLOR_OK, "FPS")
        self.ft_chart = HistoryChart("Frame time tra cambiamenti", COLOR_WARN, "ms")
        self.capture_chart = HistoryChart("Frame acquisiti al secondo", "#7ec7ff", "fps")
        charts.addWidget(self.fps_chart)
        charts.addWidget(self.ft_chart)
        charts.addWidget(self.capture_chart)
        layout.addLayout(charts, 1)

        self.status = QLabel(
            "Stima dei fotogrammi distinti visibili nella finestra; non legge i dati interni della PS5."
        )
        self.status.setWordWrap(True)
        self.status.setStyleSheet("color:#9aa8bb;padding:4px")
        layout.addWidget(self.status)
        self.setCentralWidget(root)
        self.setStyleSheet(
            "QMainWindow,QWidget{background:#111722;color:#e8edf5}"
            " QPushButton,QComboBox{background:#202b3a;border:1px solid #33435a;border-radius:6px;padding:8px}"
            " QPushButton:hover{background:#2b3a4d}"
            " QPushButton:disabled{color:#5d6b7f}"
            " QSlider::groove:horizontal{height:5px;background:#33435a}"
            " QSlider::handle:horizontal{background:#65e0b2;width:13px;margin:-5px 0;border-radius:6px}"
        )

        self.refresh_button.clicked.connect(self.refresh_windows)
        self.start_button.clicked.connect(self.start_capture)
        self.demo_button.clicked.connect(self.start_demo)
        self.stop_button.clicked.connect(self.stop_capture)
        self.export_button.clicked.connect(self.export_csv)
        self.sensitivity.valueChanged.connect(self.change_sensitivity)
        self.notice_timer = QTimer(self)
        self.notice_timer.setInterval(400)
        self.notice_timer.timeout.connect(self.refresh_measurement_notice)
        self.notice_timer.start()
        self.refresh_windows()

    # ----------------------------------------------------------------- sources
    def refresh_windows(self):
        current = self.windows.currentText()
        self.windows.clear()
        try:
            for hwnd, title in list_windows():
                self.windows.addItem(title, hwnd)
            if current:
                position = self.windows.findText(current)
                if position >= 0:
                    self.windows.setCurrentIndex(position)
            self.status.setText(
                f"Finestre visibili trovate: {self.windows.count()} · "
                "Seleziona la finestra di Chiaki-ng, oppure premi Demo."
            )
        except Exception as exc:
            self.windows.addItem("(enumera finestre non disponibile)")
            self.status.setText(f"Impossibile elencare le finestre: {exc}. La modalità Demo resta disponibile.")

    # ----------------------------------------------------------------- capture
    def start_capture(self):
        self._start("window", self.windows.currentText())

    def start_demo(self):
        self._start("demo", "Demo")

    def _start(self, source: str, title: str):
        if self._capture_running:
            return
        if source == "window" and (not title or title.startswith("(")):
            QMessageBox.information(self, "Selezione richiesta", "Apri Chiaki-ng e seleziona una finestra visibile.")
            return
        self._rows = []
        self.export_button.setEnabled(False)
        self._capture_running = True
        self._last_metrics_arrival = time.monotonic()
        self._worker = create_worker(source, title, self.sensitivity.value())
        self._thread = WorkerThread(self._worker, self)
        self._worker.frame_ready.connect(self.show_frame)
        self._worker.metrics_ready.connect(self.show_metrics)
        self._worker.status.connect(self.status.setText)
        self._worker.failed.connect(self._show_error)
        self._thread.finished.connect(self.capture_finished)
        self._thread.start()
        self.start_button.setEnabled(False)
        self.demo_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self.state_badge.setText("ACQUISIZIONE")
        self.state_badge.setStyleSheet(f"color:{COLOR_WARN};border:0;font-size:11px;font-weight:600;letter-spacing:1px")

    def _show_error(self, message: str):
        self.status.setText(message)
        QMessageBox.critical(self, "Acquisizione non riuscita", message)
        self.stop_capture()

    def change_sensitivity(self, value: int):
        self.sensitivity_value.setText(f"{value} / 16")
        if self._worker:
            self._worker.sensitivity = value

    def show_frame(self, array: np.ndarray):
        height, width, channels = array.shape
        if channels == 3:
            array = np.dstack([array, np.full((height, width, 1), 255, dtype=np.uint8)])
            channels = 4
        if channels != 4:
            return
        image = QImage(array.data, width, height, array.strides[0], QImage.Format.Format_ARGB32).copy()
        pixmap = QPixmap.fromImage(image).scaled(
            self.preview.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.preview.setPixmap(pixmap)

    def show_metrics(self, data: dict):
        self._last_metrics_arrival = time.monotonic()
        state = data.get("state", STATE_LIVE)
        fps = data["fps"]
        held = data.get("held_fps", fps)

        if state == STATE_LIVE:
            self.state_badge.setText("● LIVE")
            self.state_badge.setStyleSheet(f"color:{COLOR_OK};border:0;font-size:11px;font-weight:600")
            self.fps.setText(f"{fps:.1f}")
            self.fps.setStyleSheet(f"color:{COLOR_OK};border:0;font-size:52px;font-weight:700")
            self.fps_caption.setText("FPS VISUALI STIMATI")
        elif state == STATE_STATIC:
            # Frozen picture: keep the last stable estimate instead of zeroing it.
            self.state_badge.setText("■ IMMAGINE FERMA")
            self.state_badge.setStyleSheet(f"color:{COLOR_WARN};border:0;font-size:11px;font-weight:600")
            self.fps.setText(f"{held:.1f}" if held > 0 else "—")
            self.fps.setStyleSheet(f"color:{COLOR_WARN};border:0;font-size:52px;font-weight:700")
            self.fps_caption.setText("ULTIMO FPS VISUALE · NESSUNA VARIAZIONE")
        else:
            self.state_badge.setText("IN ATTESA")
            self.state_badge.setStyleSheet(f"color:{COLOR_IDLE};border:0;font-size:11px;font-weight:600")

        age = data.get("scene_age")
        if state == STATE_STATIC and age is not None:
            self.status.setText(
                f"Scena ferma da {age:.1f} s: nessun cambiamento visibile. "
                f"L'FPS mostrato è l'ultimo valore stabile ({held:.1f}), non zero: "
                "un gioco statico può continuare a renderizzare. "
                f"L'acquisizione resta attiva a {data['delivery_fps']:.0f} frame/s."
            )
        elif state == STATE_LIVE:
            self.status.setText(
                "FPS stimati dai cambiamenti visivi rilevati nel flusso; non sono gli FPS interni della PS5."
            )

        self.cards["average_fps"].set_value(f"{data['average_fps']:.1f} FPS")
        self.cards["low_1_percent"].set_value(f"{data['low_1_percent']:.1f} FPS")
        self.cards["low_0_1_percent"].set_value(f"{data['low_0_1_percent']:.1f} FPS")
        self.cards["frame_time_ms"].set_value(f"{data['frame_time_ms']:.2f} ms")
        self.cards["delivery_fps"].set_value(f"{data['delivery_fps']:.0f} frame/s")
        self.cards["repeat_percent"].set_value(f"{data['repeat_percent']:.1f}% ({data['repeated']})")
        self.cards["stutters"].set_value(str(data["stutters"]))
        seconds = int(data["duration"])
        self.duration.setText(f"Sessione: {seconds // 60:02d}:{seconds % 60:02d}")
        self.fps_chart.set_values(data.get("fps_history", []))
        self.ft_chart.set_values(data.get("frame_time_history", []))
        self.capture_chart.set_values(data.get("delivery_history", []))

        self._rows.append(
            {
                "timestamp": datetime.now().isoformat(timespec="milliseconds"),
                "state": state,
                "fps": round(fps, 3),
                "held_fps": round(held, 3),
                "delivery_fps": round(data["delivery_fps"], 3),
                "frame_time_ms": round(data["frame_time_ms"], 3),
                "stutters": data["stutters"],
            }
        )
        self.export_button.setEnabled(bool(self._rows))

    def refresh_measurement_notice(self):
        if not self._capture_running or self._last_metrics_arrival is None:
            return
        if time.monotonic() - self._last_metrics_arrival > 1.5:
            # Frames stopped arriving (window minimised/occluded): keep the last
            # numbers and explain why they are not updating.
            self.state_badge.setText("PAUSA ACQUISIZIONE")
            self.state_badge.setStyleSheet(f"color:{COLOR_WARN};border:0;font-size:11px;font-weight:600")
            self.status.setText(
                "Nessun frame ricevuto di recente: la finestra potrebbe essere minimizzata, coperta o chiusa. "
                "I valori restano quelli dell'ultimo aggiornamento."
            )

    def export_csv(self):
        if not self._rows:
            QMessageBox.information(self, "Nessun dato", "Avvia prima il monitor per raccogliere campioni.")
            return
        suggested = f"ps5-frame-analyzer-{datetime.now():%Y%m%d-%H%M%S}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Esporta sessione CSV", suggested, "CSV (*.csv)")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(self._rows[0]))
            writer.writeheader()
            writer.writerows(self._rows)
        self.status.setText(f"Sessione esportata: {path}")

    def stop_capture(self):
        if self._worker:
            self._worker.stop()
        self.stop_button.setEnabled(False)
        self.status.setText("Arresto acquisizione…")

    def capture_finished(self):
        self._capture_running = False
        self.start_button.setEnabled(True)
        self.demo_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self._worker = None
        self._thread = None
        self.state_badge.setText("IN ATTESA")
        self.state_badge.setStyleSheet(f"color:{COLOR_IDLE};border:0;font-size:11px;font-weight:600")
        self.status.setText(
            "Acquisizione terminata. I numeri descrivono solo la sessione visualizzata; "
            "esporta il CSV per conservarli."
        )

    def closeEvent(self, event):
        if self._worker:
            self._worker.stop()
        if self._thread:
            self._thread.quit()
            self._thread.wait(3000)
        event.accept()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ps5-frame-analyzer", description="Visual frame-rate estimator for streamed games.")
    parser.add_argument("--demo", action="store_true", help="start the synthetic feed immediately (no PS5 required)")
    parser.add_argument("--log-level", default="INFO", help="DEBUG, INFO, WARNING (default: INFO)")
    args, qt_args = parser.parse_known_args(sys.argv[1:] if argv is None else argv)

    # A --windowed PyInstaller build has no console: sys.stderr is None there.
    handlers: list[logging.Handler] = []
    try:
        handlers.append(logging.FileHandler(default_log_path(), encoding="utf-8"))
    except OSError:
        pass
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=getattr(logging, str(args.log_level).upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers or None,
    )
    app = QApplication([sys.argv[0], *qt_args])
    window = MainWindow()
    window.show()
    if args.demo:
        QTimer.singleShot(150, window.start_demo)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
