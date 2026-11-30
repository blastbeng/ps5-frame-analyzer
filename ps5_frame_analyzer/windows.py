"""Windows-specific enumeration of visible top-level windows."""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

_OWN_TITLES = ("PS5 Frame Analyzer",)


def list_windows() -> list[tuple[int, str]]:
    """Return ``(hwnd, title)`` for visible, non-owned, non-minimised windows."""
    try:
        import win32con
        import win32gui
    except ImportError as exc:  # pragma: no cover - Windows only
        raise RuntimeError(
            "pywin32 non è installato: `pip install pywin32`. In alternativa usa la modalità Demo."
        ) from exc

    results: list[tuple[int, str]] = []

    def visit(hwnd: int, _extra: object) -> None:
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return
        title = win32gui.GetWindowText(hwnd).strip()
        if not title or title.startswith(_OWN_TITLES):
            return
        if win32gui.GetWindow(hwnd, win32con.GW_OWNER) != 0:
            return
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        if right - left < 160 or bottom - top < 120:
            return
        results.append((hwnd, title))

    win32gui.EnumWindows(visit, None)
    return sorted(results, key=lambda item: item[1].casefold())


__all__ = ["list_windows"]
