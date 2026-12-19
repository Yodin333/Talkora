"""Personal AI — application entry point.

Launches the PySide6 desktop application (``app.interface.main_window.run``),
which builds the real voice/AI engine through ``app.core.bootstrap`` and wires
it to the UI through ``EngineBridge``.

Run with the project virtual environment::

    .\\venv\\Scripts\\python.exe main.py

Live AI replies need ``GROQ_API_KEY`` in the project ``.env`` (see
``.env.example``). Without it the app still opens and shows a clear message.
"""

from __future__ import annotations

import sys


def main() -> int:
    """Start Personal AI and return a process exit code."""
    try:
        from app.core.config import configure_cpu_environment

        configure_cpu_environment()
        from app.interface.main_window import run
    except ImportError:
        print("Personal AI - desktop interface is not available in this environment.")
        print("Install dependencies with: .\\venv\\Scripts\\python.exe -m pip install -r requirements-dev.txt")
        return 1

    return int(run() or 0)


if __name__ == "__main__":
    sys.exit(main())
