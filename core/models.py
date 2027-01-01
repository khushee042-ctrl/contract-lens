"""Domain data models for ContractLens."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ContractRecord:
    """Structured representation of an analyzed business contract."""

    id: str
    title: str
    filename: str
    file_path: str
    contract_type: str
    parties: list[dict[str, Any]]
    effective_date: str | None
    expiration_date: str | None
    auto_renewal: bool
    renewal_notice_days: int | None
    notice_deadline_date: str | None
    payment_terms: list[dict[str, Any]]
    health_score: int
    executive_summary: str
    model_trace: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


@dataclass
class ChunkRecord:
    """Page-anchored contract chunk for hybrid RAG and clause alignment."""

    id: str
    contract_id: str
    page_number: int
    section_title: str
    content: str
    embedding: list[float] = field(default_factory=list)


@dataclass
class RiskRecord:
    """Risky clause or missing protection identified against the playbook."""

    id: str
    contract_id: str
    kind: str  # "risky_clause" | "missing_clause"
    pillar: str  # "Liability" | "Renewal" | "Termination" | "Payment" | "Privacy" | "IP" | "General"
    severity: str  # "high" | "medium" | "low"
    title: str
    explanation: str
    suggested_redline: str
    source_page: int | None
    source_quote: str | None
    consensus_verified: bool = False
    consensus_note: str = ""


@dataclass
class ObligationRecord:
    """Trackable contractual obligation with owner and due rule."""

    id: str
    contract_id: str
    owner: str  # "Us" | "Counterparty"
    action_title: str
    due_date: str | None
    due_rule: str
    recurrence: str  # "once" | "monthly" | "quarterly" | "annual"
    status: str  # "pending" | "completed" | "overdue"
    source_page: int | None
    source_quote: str | None


@dataclass
class ReminderRecord:
    """Scheduled deadline reminder derived deterministically from contract dates."""

    id: str
    contract_id: str
    obligation_id: str | None
    trigger_date: str
    message: str
    channel: str
    sent: bool = False
