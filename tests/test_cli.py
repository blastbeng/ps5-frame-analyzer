import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(*args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("QT_QPA_PLATFORM", None)
    return subprocess.run(
        [sys.executable, "-m", "ps5_frame_analyzer", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )


def test_version_flag():
    result = run_cli("--version")
    assert result.returncode == 0
    assert "PS5 Frame Analyzer" in result.stdout


def test_self_test_passes():
    result = run_cli("--self-test")
    assert result.returncode == 0, result.stderr or result.stdout
    report = json.loads(result.stdout)
    assert report["ok"] is True
    names = {check["name"] for check in report["checks"]}
    assert "static_scene_holds_fps" in names
    assert "capture_backend_available" in names
