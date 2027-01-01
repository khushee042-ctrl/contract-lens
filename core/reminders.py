"""Deadline reminder evaluation and periodic in-app alert checks."""

from __future__ import annotations

import threading
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from core import storage


def run_reminder_check(
    days_ahead: int = 30,
    db_path: Path | str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any]:
    """Evaluate reminders due within `days_ahead` and mark newly triggered in-app alerts."""
    cutoff = (date.today() + timedelta(days=days_ahead)).isoformat()
    due = storage.list_due_reminders(up_to_date=cutoff, db_path=db_path, owner_id=owner_id, include_demo=owner_id is None)
    unsent = [r for r in due if not r["sent"]]

    if unsent:
        storage.mark_reminders_sent([r["id"] for r in unsent], db_path=db_path)

    return {
        "checked_up_to": cutoff,
        "due_count": len(due),
        "newly_triggered": unsent,
        "reminders": storage.list_due_reminders(up_to_date=cutoff, db_path=db_path, owner_id=owner_id),
    }


def start_reminder_scheduler(stop_event: threading.Event, interval_seconds: int = 21600) -> threading.Thread:
    """Run periodic background reminder checks in a daemon thread."""

    def _loop() -> None:
        while not stop_event.is_set():
            try:
                run_reminder_check()
            except Exception:
                pass
            stop_event.wait(interval_seconds)

    thread = threading.Thread(target=_loop, daemon=True, name="contractlens-reminders")
    thread.start()
    return thread
