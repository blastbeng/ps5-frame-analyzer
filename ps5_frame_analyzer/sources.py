"""Deterministic synthetic capture feed.

Used by demo mode (``python -m ps5_frame_analyzer --demo``), by the headless
self-test and by the unit tests. It lets the whole pipeline run on any
operating system without a console, Chiaki-ng or a capture card.
"""
from __future__ import annotations

import numpy as np

# BGR tuples: the capture buffer is BGRA.
_PARTICLES = (
    (70, 200, 245),
    (90, 120, 255),
    (200, 120, 230),
    (120, 230, 120),
    (240, 180, 90),
)


class SyntheticGameFeed:
    """Render a deterministic "gameplay" BGRA frame for a given index."""

    def __init__(
        self,
        width: int = 960,
        height: int = 540,
        fps: float = 60.0,
        motion: bool = True,
        noise: int = 0,
        seed: int = 7,
    ):
        self.width = int(width)
        self.height = int(height)
        self.fps = float(fps)
        self.motion = bool(motion)
        self.noise = int(noise)
        self._background = self._build_background()
        self._hud = self._build_hud()
        self._star_x, self._star_y = self._build_stars(seed, count=700)
        self._speckle = None
        if self.noise > 0:
            rng = np.random.default_rng(seed)
            self._speckle = rng.integers(-self.noise, self.noise + 1, (self.height, self.width, 1), dtype=np.int16)

    # ------------------------------------------------------------- background
    def _build_background(self) -> np.ndarray:
        h, w = self.height, self.width
        ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
        xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
        top = np.array([16, 12, 30], dtype=np.float32)
        bottom = np.array([10, 40, 52], dtype=np.float32)
        image = np.empty((h, w, 3), dtype=np.float32)
        for channel in range(3):
            image[..., channel] = top[channel] * (1.0 - ys) + bottom[channel] * ys
        band = np.exp(-(((xs * 0.85 + ys * 0.55) - 0.92) ** 2) / 0.03) * 28.0
        image += band[..., None]
        rgb = np.clip(image, 0, 255).astype(np.uint8)
        bgra = np.empty((h, w, 4), dtype=np.uint8)
        bgra[..., 0] = rgb[..., 2]
        bgra[..., 1] = rgb[..., 1]
        bgra[..., 2] = rgb[..., 0]
        bgra[..., 3] = 255
        return bgra

    def _build_hud(self) -> np.ndarray:
        """Static overlay kept in the excluded margins."""
        h, w = self.height, self.width
        hud = np.zeros((h, w, 1), dtype=np.uint8)
        hud[: max(1, int(h * 0.05)), : max(1, int(w * 0.42))] = 70
        hud[h - max(1, int(h * 0.06)) :, w - max(1, int(w * 0.15)) :] = 55
        return hud

    def _build_stars(self, seed: int, count: int) -> tuple[np.ndarray, np.ndarray]:
        rng = np.random.default_rng(seed)
        xs = rng.integers(0, self.width, count)
        ys = rng.integers(int(self.height * 0.10), int(self.height * 0.95), count)
        return xs, ys

    # ------------------------------------------------------------------ frame
    def frame(self, index: int, motion: bool | None = None) -> np.ndarray:
        """Return the BGRA frame for ``index`` (identical index -> identical pixels)."""
        moving = self.motion if motion is None else bool(motion)
        image = self._background.copy()
        if moving:
            self._draw_scene(image, index / max(self.fps, 1.0))
        if self._speckle is not None and moving:
            shifted = np.roll(self._speckle, index % 17, axis=1)
            image[..., :3] = np.clip(image[..., :3].astype(np.int16) + shifted, 0, 255).astype(np.uint8)
        image[..., 3] = 255
        return image

    def _draw_scene(self, image: np.ndarray, t: float) -> None:
        h, w = self.height, self.width

        # parallax starfield: the cheapest way to move a lot of pixels
        shift = int(t * 520) % w
        drift = int(t * 34) % max(1, h)
        self._draw_stars(image, shift, drift)

        # ground
        self._fill(image, 0, int(h * 0.82), w, h - int(h * 0.82), (12, 20, 28))

        # scrolling lane markers
        offset = int(t * 260) % 220
        for x in range(-220, w + 220, 220):
            self._fill(image, x + offset, int(h * 0.875), 110, 10, (60, 88, 104))

        # moving obstacles
        for i, color in enumerate(_PARTICLES):
            phase = t * (0.55 + 0.11 * i) + i * 0.85
            box_w, box_h = 150 - 12 * i, 46 - 3 * i
            x = int((0.5 + 0.38 * np.sin(phase)) * (w - box_w))
            y = int(h * (0.14 + 0.115 * i) + 16 * np.sin(phase * 1.9))
            self._fill(image, x, y, box_w, box_h, color)

        # player ship
        player_x = int((0.5 + 0.30 * np.sin(t * 1.15)) * (w - 92))
        player_y = int(h * 0.63 + 10 * np.sin(t * 2.3))
        self._fill(image, player_x + 34, player_y, 20, 16, (150, 228, 96))
        self._fill(image, player_x, player_y + 16, 88, 14, (120, 200, 90))
        self._fill(image, player_x + 26, player_y + 30, 12, 26, (200, 240, 140))
        self._fill(image, player_x + 52, player_y + 30, 12, 26, (200, 240, 140))

        # projectiles
        shot = int(t * 900) % 160
        for i in range(3):
            self._fill(image, player_x + 40, player_y - shot + i * 160, 6, 26, (255, 240, 180))

        # HUD bars blended in the border area
        hud = self._hud
        image[..., :3] = np.clip(image[..., :3].astype(np.int16) + hud.astype(np.int16) // 2, 0, 255).astype(np.uint8)

    def _draw_stars(self, image: np.ndarray, shift: int, drift: int) -> None:
        h = self.height
        xs = (self._star_x - shift) % image.shape[1]
        ys = (self._star_y + drift) % h
        ys = np.clip(ys, 0, h - 2)
        xs = np.clip(xs, 0, image.shape[1] - 2)
        for dy in range(2):
            for dx in range(2):
                image[ys + dy, xs + dx, 0] = 210
                image[ys + dy, xs + dx, 1] = 226
                image[ys + dy, xs + dx, 2] = 240

    @staticmethod
    def _fill(image: np.ndarray, x: int, y: int, width: int, height: int, color: tuple[int, int, int]) -> None:
        if width <= 0 or height <= 0:
            return
        h, w = image.shape[:2]
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + width), min(h, y + height)
        if x0 >= x1 or y0 >= y1:
            return
        image[y0:y1, x0:x1, 0] = color[0]
        image[y0:y1, x0:x1, 1] = color[1]
        image[y0:y1, x0:x1, 2] = color[2]
        image[y0:y1, x0:x1, 3] = 255


__all__ = ["SyntheticGameFeed"]
