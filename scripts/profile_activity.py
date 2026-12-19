"""Stage 8 local profiling helper for the Activity page (no keys/hardware).

Run from the project root with the project venv::

    $env:QT_QPA_PLATFORM='offscreen'
    .\\venv\\Scripts\\python.exe scripts\\profile_activity.py

It measures only UI-side work: applying real ``TimingEvent`` payloads, adding
error rows and refreshing status. Engine TTFA/RAM comes from real smoke records
in ``docs/TESTING.md``; this script does not simulate hardware or network.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from app.core.events import TimingEvent
from app.core.timing import ProcessCpuSampler, sample_process_ram_mb
from app.interface.pages.activity_page import ActivityPage
from app.interface.themes.manager import ThemeManager

EVENTS = 200
ERRORS = 50


def _event(index: int) -> TimingEvent:
    return TimingEvent(
        turn_id=index + 1,
        first_audio_s=1.2 + (index % 10) * 0.01,
        stt_s=0.35,
        first_token_s=0.28,
        text_complete_s=1.05,
        total_s=2.6,
        ram_mb=610.0 + index % 5,
        cpu_percent=18.0 + index % 7,
    )


def main() -> int:
    app = QApplication.instance() or QApplication([])
    theme = ThemeManager("dark", app)
    page = ActivityPage(theme)
    page.show()

    ram_before = sample_process_ram_mb()
    cpu = ProcessCpuSampler()
    wall_start = time.perf_counter()

    start = time.perf_counter()
    for index in range(EVENTS):
        page.on_timing_event(_event(index))
    timing_ms = (time.perf_counter() - start) * 1000.0

    start = time.perf_counter()
    for index in range(ERRORS):
        page.on_error(f"Profile error {index + 1}: service temporarily unavailable.")
    error_ms = (time.perf_counter() - start) * 1000.0

    start = time.perf_counter()
    for _ in range(EVENTS):
        page.refresh_status()
    status_ms = (time.perf_counter() - start) * 1000.0

    app.processEvents()
    wall_ms = (time.perf_counter() - wall_start) * 1000.0
    cpu_percent = cpu.percent(wall_ms / 1000.0)
    ram_after = sample_process_ram_mb()

    print("Stage 8 Activity UI profile (offscreen, no keys/hardware)")
    print(f"events={EVENTS} errors={ERRORS}")
    print(f"timing_update_total_ms={timing_ms:.1f}")
    print(f"timing_update_per_event_ms={timing_ms / EVENTS:.3f}")
    print(f"error_add_total_ms={error_ms:.1f}")
    print(f"status_refresh_total_ms={status_ms:.1f}")
    print(f"wall_total_ms={wall_ms:.1f}")
    print(f"ram_before_mb={'-' if ram_before is None else f'{ram_before:.1f}'}")
    print(f"ram_after_mb={'-' if ram_after is None else f'{ram_after:.1f}'}")
    print(f"cpu_percent_of_one_core={'-' if cpu_percent is None else f'{cpu_percent:.1f}'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
