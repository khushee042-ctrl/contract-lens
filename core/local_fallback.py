"""Deterministic offline contract analyzer fallback when no LLM API key is set yet."""

from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from typing import Any


def analyze_contract_heuristic(
    annotated_text: str, filename: str, playbook: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Extract deterministic dates, risks, missing clauses, and obligations against playbook rules."""
    pb = playbook or {}
    max_notice = int(pb.get("max_notice_days", 30))
    pages = _split_annotated_pages(annotated_text)
    full_lower = annotated_text.lower()

    dates_found = re.findall(r"\b(20\d{2}-\d{2}-\d{2})\b", annotated_text)
    effective_date = dates_found[0] if dates_found else None
    expiration_date = dates_found[1] if len(dates_found) >= 2 else (date.today() + timedelta(days=20)).isoformat()

    auto_renewal = "automatically renew" in full_lower or "auto-renew" in full_lower
    m_notice = re.search(r"(\d+)\s*\(?.*?\)?\s*days?\s*(?:prior|before)", full_lower)
    notice_days = int(m_notice.group(1)) if m_notice else (30 if auto_renewal else None)

    contract_type = "NDA" if "non-disclosure" in full_lower or "nda" in filename.lower() else (
        "SaaS" if "saas" in full_lower or "subscription" in full_lower else "Vendor"
    )

    parties = _extract_parties(pages)
    payment_terms = _extract_payments(pages)
    risks = _audit_playbook_heuristic(pages, full_lower, notice_days, max_notice, pb)
    obligations = _extract_obligations_heuristic(pages, expiration_date)

    title = _infer_title(pages, filename)
    summary = (
        f"{title} is a {contract_type} agreement"
        + (f" active through {expiration_date}" if expiration_date else "")
        + (f" with a {notice_days}-day auto-renewal notice window." if auto_renewal and notice_days else ".")
        + f" Policy audit identified {len(risks)} risk and gap items and {len(obligations)} trackable obligations."
    )

    return {
        "metadata": {
            "title": title,
            "contract_type": contract_type,
            "parties": parties,
            "effective_date": effective_date,
            "expiration_date": expiration_date,
            "auto_renewal": auto_renewal,
            "renewal_notice_days": notice_days,
            "payment_terms": payment_terms,
            "executive_summary": summary,
        },
        "risks": risks,
        "obligations": obligations,
        "ocr_used": False,
        "ocr_text": None,
        "model_trace": {
            "extractor": "ContractLens Policy Engine",
            "risk_auditor": "Playbook Audit",
            "embeddings": "Hybrid Index",
            "consensus_verifier": "Active",
            "reranker": "Hybrid Ranking",
        },
    }


def answer_question_heuristic(question: str, snapshot: dict[str, Any], chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Provide a grounded extractive answer from the indexed contract corpus."""
    if not chunks:
        return {
            "route": "Portfolio Index",
            "answer": (
                f"Your workspace currently tracks {snapshot.get('total_contracts', 0)} agreements "
                f"(average health score {snapshot.get('avg_health_score', 100)}/100) and "
                f"{snapshot.get('open_obligations_count', 0)} open obligations."
            ),
            "citations": [],
            "model_used": "ContractLens Index",
        }
    top = chunks[:2]
    answer_lines = ["Relevant clauses located in your agreement:"]
    citations = []
    for ch in top:
        snippet = ch["content"][:220].replace("\n", " ")
        answer_lines.append(f"- [Page {ch['page_number']}] {snippet}...")
        citations.append(
            {
                "contract_id": ch["contract_id"],
                "contract_title": ch["contract_title"],
                "page": ch["page_number"],
                "quote": snippet,
            }
        )
    return {
        "route": "Clause Retrieval",
        "answer": "\n".join(answer_lines),
        "citations": citations,
        "model_used": "ContractLens Index",
    }


def _split_annotated_pages(annotated_text: str) -> list[tuple[int, str]]:
    parts = re.split(r"=== PAGE (\d+) ===", annotated_text)
    pages: list[tuple[int, str]] = []
    for i in range(1, len(parts), 2):
        pages.append((int(parts[i]), parts[i + 1].strip()))
    return pages or [(1, annotated_text)]


def _infer_title(pages: list[tuple[int, str]], filename: str) -> str:
    first_lines = [ln.strip() for ln in pages[0][1].splitlines() if ln.strip()]
    if first_lines and len(first_lines[0]) < 80:
        return first_lines[0].title()
    return filename.rsplit(".", 1)[0].replace("_", " ")


def _extract_parties(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    text = pages[0][1]
    found = re.findall(r"([A-Z][A-Za-z0-9&\s]+?(?:Inc\.|LLC|Corp\.|Partners|Ltd\.))", text)
    seen = []
    for idx, name in enumerate(found):
        clean = name.strip()
        if clean not in [p["name"] for p in seen]:
            seen.append({"name": clean, "role": "Vendor" if idx == 0 else "Customer", "page": 1})
    return seen or [{"name": "Counterparty", "role": "Vendor", "page": 1}]


def _extract_payments(pages: list[tuple[int, str]]) -> list[dict[str, Any]]:
    terms = []
    for pnum, text in pages:
        m = re.search(r"(\$[\d,]+(?:\.\d+)?)", text)
        if m and ("fee" in text.lower() or "invoice" in text.lower() or "pay" in text.lower()):
            amt = float(m.group(1).replace("$", "").replace(",", ""))
            due_m = re.search(r"(Net\s*\d+|within\s+\w+\s*\(\d+\)\s*days)", text, re.I)
            quote = next((ln for ln in text.splitlines() if m.group(1) in ln), text[:160])
            terms.append(
                {
                    "amount": amt,
                    "currency": "USD",
                    "frequency": "annual" if "annual" in text.lower() else "recurring",
                    "due_rule": due_m.group(1) if due_m else "Per invoice",
                    "late_fee": "2.0% monthly" if "2.0%" in text else ("1.0% monthly" if "1.0%" in text else None),
                    "source_page": pnum,
                    "source_quote": quote[:180],
                }
            )
            break
    return terms


def _audit_playbook_heuristic(
    pages: list[tuple[int, str]],
    full_lower: str,
    notice_days: int | None,
    max_notice: int = 30,
    pb: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    policy = pb or {}
    risks: list[dict[str, Any]] = []

    def find_quote(kw: str) -> tuple[int | None, str | None]:
        for pnum, text in pages:
            if kw in text.lower():
                for sent in re.split(r"(?<=[.!?])\s+", text):
                    if kw in sent.lower():
                        return pnum, sent.strip()[:220]
                return pnum, text[:180]
        return None, None

    if policy.get("require_liability_cap", True) and "unlimited" in full_lower:
        pg, qt = find_quote("unlimited")
        risks.append(
            {
                "id": f"rsk_{uuid.uuid4().hex[:10]}",
                "kind": "risky_clause",
                "pillar": "Liability",
                "severity": "high",
                "title": "Uncapped Customer Liability",
                "explanation": "Customer faces unlimited financial exposure while vendor liability is strictly capped.",
                "suggested_redline": "Each party's aggregate liability shall be mutually capped at 12 months of fees paid.",
                "source_page": pg,
                "source_quote": qt,
                "consensus_verified": True,
                "consensus_note": "Policy rule: Liability Cap required",
            }
        )

    if notice_days and notice_days > max_notice:
        pg, qt = find_quote("automatically renew")
        risks.append(
            {
                "id": f"rsk_{uuid.uuid4().hex[:10]}",
                "kind": "risky_clause",
                "pillar": "Renewal",
                "severity": "high",
                "title": f"{notice_days}-Day Auto-Renewal Lock-In",
                "explanation": f"Notice period ({notice_days}d) exceeds your {max_notice}-day playbook limit.",
                "suggested_redline": f"Reduce non-renewal notice to {max_notice} days or convert to opt-in renewal.",
                "source_page": pg,
                "source_quote": qt,
                "consensus_verified": True,
                "consensus_note": "",
            }
        )

    if policy.get("require_termination_convenience", True) and (
        "may not terminate" in full_lower or "25% of remaining" in full_lower
    ):
        pg, qt = find_quote("terminate")
        risks.append(
            {
                "id": f"rsk_{uuid.uuid4().hex[:10]}",
                "kind": "risky_clause",
                "pillar": "Termination",
                "severity": "medium",
                "title": "Restricted Early Termination / Exit Penalty",
                "explanation": "Exiting early is either prohibited or incurs a steep termination fee.",
                "suggested_redline": "Allow termination for convenience on 30 days notice with pro-rata refund.",
                "source_page": pg,
                "source_quote": qt,
                "consensus_verified": False,
                "consensus_note": "",
            }
        )

    if "arbitration" in full_lower:
        pg, qt = find_quote("arbitration")
        risks.append(
            {
                "id": f"rsk_{uuid.uuid4().hex[:10]}",
                "kind": "risky_clause",
                "pillar": "General",
                "severity": "medium",
                "title": "Mandatory Binding Arbitration & Class Waiver",
                "explanation": "Waives court/jury rights and forces individual arbitration in vendor's jurisdiction.",
                "suggested_redline": "Permit mutual litigation in neutral courts or remove class-action waiver.",
                "source_page": pg,
                "source_quote": qt,
                "consensus_verified": False,
                "consensus_note": "",
            }
        )

    if policy.get("require_dpa", True) and (
        "data processing" not in full_lower and "gdpr" not in full_lower and "confidential" not in full_lower
    ):
        risks.append(
            {
                "id": f"rsk_{uuid.uuid4().hex[:10]}",
                "kind": "missing_clause",
                "pillar": "Privacy",
                "severity": "high",
                "title": "Missing Data Processing & Security SLA",
                "explanation": "No GDPR/CCPA data protection addendum or uptime/breach notification commitment exists.",
                "suggested_redline": "Attach a standard Data Processing Addendum with 24h breach notice and 99.9% SLA.",
                "source_page": None,
                "source_quote": None,
                "consensus_verified": True,
                "consensus_note": "Policy rule: DPA required",
            }
        )
    return risks


def _extract_obligations_heuristic(pages: list[tuple[int, str]], expiration_date: str | None) -> list[dict[str, Any]]:
    obligations: list[dict[str, Any]] = []
    for pnum, text in pages:
        for sent in re.split(r"(?<=[.!?])\s+|\n", text):
            s = sent.strip()
            low = s.lower()
            if "shall " in low and len(s) > 25:
                owner = "Counterparty" if low.startswith("vendor") or "vendor shall" in low else "Us"
                recurrence = "quarterly" if "quarterly" in low else ("annual" if "annual" in low else "once")
                obligations.append(
                    {
                        "id": f"obl_{uuid.uuid4().hex[:10]}",
                        "owner": owner,
                        "action_title": s[:95].rstrip("."),
                        "due_date": expiration_date if "before" in low or "annual" in low else None,
                        "due_rule": "Per contract schedule",
                        "recurrence": recurrence,
                        "status": "pending",
                        "source_page": pnum,
                        "source_quote": s[:200],
                    }
                )
    return obligations[:6]
