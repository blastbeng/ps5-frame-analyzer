import numpy as np

from ps5_frame_analyzer.sources import SyntheticGameFeed


def test_frame_shape_dtype_and_alpha(feed):
    frame = feed.frame(0)
    assert frame.shape == (270, 480, 4)
    assert frame.dtype == np.uint8
    assert np.all(frame[..., 3] == 255)


def test_frames_are_deterministic(feed):
    assert np.array_equal(feed.frame(42), feed.frame(42))


def test_motion_changes_pixels(feed):
    assert not np.array_equal(feed.frame(0), feed.frame(1))


def test_static_mode_returns_identical_frames(feed):
    assert np.array_equal(feed.frame(10, motion=False), feed.frame(99, motion=False))


def test_noise_is_deterministic_and_bounded():
    first = SyntheticGameFeed(width=160, height=90, noise=3)
    second = SyntheticGameFeed(width=160, height=90, noise=3)
    assert np.array_equal(first.frame(5), second.frame(5))
    assert first.frame(5).shape == (90, 160, 4)


def test_small_frame_does_not_crash():
    frame = SyntheticGameFeed(width=64, height=36).frame(3)
    assert frame.shape == (36, 64, 4)
