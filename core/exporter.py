"""iCalendar (.ics) exporter for contract renewal notice deadlines and obligations."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from core import storage


def _ics_escape(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\n", "\\n")
    )


def export_deadlines_to_ics(db_path: str | None = None, owner_id: str | None = None) -> str:
    """Export all contract notice deadlines, expirations, and dated obligations as RFC-5545 .ics."""
    contracts = storage.list_contracts(db_path, owner_id=owner_id)
    snapshot = storage.get_portfolio_snapshot(db_path, owner_id=owner_id)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ContractLens//Legal Deadline & Obligation Tracker//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:ContractLens Deadlines",
    ]

    for c in contracts:
        target = c.get("notice_deadline_date") or c.get("expiration_date")
        if not target:
            continue
        try:
            d = date.fromisoformat(target)
        except ValueError:
            continue
        dt_start = d.strftime("%Y%m%d")
        dt_end = (d + timedelta(days=1)).strftime("%Y%m%d")
        kind = "Cancel Notice Deadline" if c.get("notice_deadline_date") else "Contract Expiration"
        summary = f"[{kind}] {c['title']}"
        desc = f"Type: {c['contract_type']} | Health Score: {c['health_score']}/100 | File: {c['filename']}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{c['id']}-deadline@contractlens.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "END:VEVENT",
            ]
        )

    for ob in snapshot.get("all_obligations", []):
        due = ob.get("due_date")
        if not due:
            continue
        try:
            d = date.fromisoformat(due)
        except ValueError:
            continue
        dt_start = d.strftime("%Y%m%d")
        dt_end = (d + timedelta(days=1)).strftime("%Y%m%d")
        summary = f"[{ob['owner']} Duty] {ob['action_title']}"
        desc = f"Contract: {ob.get('contract_title', '')} | Rule: {ob.get('due_rule', '')} | Page {ob.get('source_page') or 1}"
        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{ob['id']}@contractlens.local",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{dt_start}",
                f"DTEND;VALUE=DATE:{dt_end}",
                f"SUMMARY:{_ics_escape(summary)}",
                f"DESCRIPTION:{_ics_escape(desc)}",
                "END:VEVENT",
            ]
        )

    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
