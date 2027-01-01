"""Deterministic date math, reminder generation, and health scoring."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any


REMINDER_OFFSETS_DAYS = (90, 60, 30, 7)

SEVERITY_PENALTIES = {
    "high": 20,
    "medium": 10,
    "low": 4,
}


def parse_iso_date(value: str | None) -> date | None:
    """Parse YYYY-MM-DD strings safely without raising on malformed values."""
    if not value or not isinstance(value, str):
        return None
    cleaned = value.strip()[:10]
    try:
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    except ValueError:
        return None


def compute_notice_deadline(
    expiration_date: str | None,
    auto_renewal: bool,
    renewal_notice_days: int | None,
) -> str | None:
    """Calculate exact last day to cancel an auto-renewing contract."""
    exp = parse_iso_date(expiration_date)
    if not exp or not auto_renewal:
        return None
    days = renewal_notice_days if isinstance(renewal_notice_days, int) and renewal_notice_days >= 0 else 30
    deadline = exp - timedelta(days=days)
    return deadline.isoformat()


def compute_health_score(risks: list[dict[str, Any]]) -> int:
    """Compute a deterministic 0-100 contract health score from audited risks and gaps."""
    score = 100
    for item in risks:
        severity = str(item.get("severity", "low")).lower()
        penalty = SEVERITY_PENALTIES.get(severity, 5)
        if item.get("kind") == "missing_clause" and severity == "high":
            penalty += 5
        score -= penalty
    return max(0, min(100, score))


def generate_contract_reminders(
    contract_id: str,
    contract_title: str,
    expiration_date: str | None,
    notice_deadline_date: str | None,
    obligations: list[dict[str, Any]],
    reference_date: date | None = None,
) -> list[dict[str, Any]]:
    """Build milestone reminders (90/60/30/7 days prior) for renewals and obligations."""
    today = reference_date or date.today()
    reminders: list[dict[str, Any]] = []

    def add_milestones(target_str: str | None, label: str, obligation_id: str | None = None) -> None:
        target = parse_iso_date(target_str)
        if not target:
            return
        for offset in REMINDER_OFFSETS_DAYS:
            trigger = target - timedelta(days=offset)
            if trigger >= today - timedelta(days=1):
                reminders.append(
                    {
                        "id": f"rem_{contract_id}_{obligation_id or 'renewal'}_{offset}d",
                        "contract_id": contract_id,
                        "obligation_id": obligation_id,
                        "trigger_date": trigger.isoformat(),
                        "message": f"[{offset}d prior] {contract_title}: {label} (due {target.isoformat()})",
                        "channel": "in_app",
                        "sent": False,
                    }
                )
        # Immediate urgent reminder if deadline is already within 30 days
        days_left = (target - today).days
        if 0 <= days_left <= 30:
            reminders.append(
                {
                    "id": f"rem_{contract_id}_{obligation_id or 'renewal'}_urgent",
                    "contract_id": contract_id,
                    "obligation_id": obligation_id,
                    "trigger_date": today.isoformat(),
                    "message": f"URGENT ({days_left}d left) {contract_title}: {label} on {target.isoformat()}",
                    "channel": "in_app",
                    "sent": False,
                }
            )

    if notice_deadline_date:
        add_milestones(notice_deadline_date, "Auto-renewal cancellation notice deadline")
    elif expiration_date:
        add_milestones(expiration_date, "Contract expiration date")

    for idx, ob in enumerate(obligations):
        due = ob.get("due_date")
        if due:
            ob_id = ob.get("id") or f"ob_{idx}"
            add_milestones(due, f"Obligation ({ob.get('owner', 'Us')}): {ob.get('action_title', 'Action due')}", ob_id)

    return reminders
