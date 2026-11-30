"""Entry point for ``python -m ps5_frame_analyzer``."""
from __future__ import annotations

import sys


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if "--version" in argv or "-V" in argv:
        from ps5_frame_analyzer import __version__

        print(f"PS5 Frame Analyzer {__version__}")
        return 0

    if "--self-test" in argv:
        from ps5_frame_analyzer.selftest import run_self_test

        return run_self_test(verbose="--verbose" in argv)

    from ps5_frame_analyzer.ui import main as gui_main

    return gui_main(argv)


if __name__ == "__main__":
    raise SystemExit(main())
