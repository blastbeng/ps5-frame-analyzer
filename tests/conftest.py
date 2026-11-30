import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture()
def feed():
    from ps5_frame_analyzer.sources import SyntheticGameFeed

    return SyntheticGameFeed(width=480, height=270, fps=60.0)


@pytest.fixture()
def bgra_frame():
    def make(seed: int = 0, width: int = 320, height: int = 240) -> np.ndarray:
        rng = np.random.default_rng(seed)
        return rng.integers(0, 256, (height, width, 4), dtype=np.uint8)

    return make
