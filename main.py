"""Personal AI — application entry point.

Stage 1 scaffold: the desktop interface is implemented in Stage 2. Once
``app.interface.main_window.run`` exists this entry point launches it;
until then it prints a short status message and exits cleanly.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Start Personal AI and return a process exit code."""
    try:
        from app.interface.main_window import run
    except ImportError:
        print("Personal AI - Stage 1 project scaffold is ready.")
        print("The desktop interface is planned for Stage 2 (see docs/TASKS.md).")
        return 0

    return int(run() or 0)


if __name__ == "__main__":
    sys.exit(main())
