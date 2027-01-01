"""SQLite persistence and hybrid vector + keyword retrieval for ContractLens."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any, Iterator


DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "contractlens.db"


@contextmanager
def get_connection(db_path: Path | str | None = None) -> Iterator[sqlite3.Connection]:
    """Open SQLite connection with row factory, foreign keys, commit/rollback, and guaranteed close."""
    target = Path(db_path) if db_path else DEFAULT_DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | str | None = None) -> None:
    """Create all ContractLens relational and vector tables if missing."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS contracts (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                contract_type TEXT NOT NULL,
                parties_json TEXT NOT NULL,
                effective_date TEXT,
                expiration_date TEXT,
                auto_renewal INTEGER NOT NULL DEFAULT 0,
                renewal_notice_days INTEGER,
                notice_deadline_date TEXT,
                payment_terms_json TEXT NOT NULL,
                health_score INTEGER NOT NULL,
                executive_summary TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'In Review',
                model_trace_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS playbook (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                max_notice_days INTEGER NOT NULL DEFAULT 30,
                require_liability_cap INTEGER NOT NULL DEFAULT 1,
                require_dpa INTEGER NOT NULL DEFAULT 1,
                require_termination_convenience INTEGER NOT NULL DEFAULT 1,
                max_renewal_uplift_pct INTEGER NOT NULL DEFAULT 5
            );

            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
                page_number INTEGER NOT NULL,
                section_title TEXT NOT NULL,
                content TEXT NOT NULL,
                embedding_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS risks (
                id TEXT PRIMARY KEY,
                contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                pillar TEXT NOT NULL,
                severity TEXT NOT NULL,
                title TEXT NOT NULL,
                explanation TEXT NOT NULL,
                suggested_redline TEXT NOT NULL,
                source_page INTEGER,
                source_quote TEXT,
                consensus_verified INTEGER NOT NULL DEFAULT 0,
                consensus_note TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS obligations (
                id TEXT PRIMARY KEY,
                contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
                owner TEXT NOT NULL,
                action_title TEXT NOT NULL,
                due_date TEXT,
                due_rule TEXT NOT NULL,
                recurrence TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                source_page INTEGER,
                source_quote TEXT
            );

            CREATE TABLE IF NOT EXISTS reminders (
                id TEXT PRIMARY KEY,
                contract_id TEXT NOT NULL REFERENCES contracts(id) ON DELETE CASCADE,
                obligation_id TEXT,
                trigger_date TEXT NOT NULL,
                message TEXT NOT NULL,
                channel TEXT NOT NULL DEFAULT 'in_app',
                sent INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        cols = {r[1] for r in conn.execute("PRAGMA table_info(contracts)").fetchall()}
        if "status" not in cols:
            conn.execute("ALTER TABLE contracts ADD COLUMN status TEXT NOT NULL DEFAULT 'In Review'")
        conn.execute("INSERT OR IGNORE INTO playbook (id) VALUES (1)")


def save_contract_bundle(
    contract: dict[str, Any],
    chunks: list[dict[str, Any]],
    risks: list[dict[str, Any]],
    obligations: list[dict[str, Any]],
    reminders: list[dict[str, Any]],
    db_path: Path | str | None = None,
) -> None:
    """Persist a fully analyzed contract and all extracted artifacts atomically."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO contracts (
                id, title, filename, file_path, contract_type, parties_json,
                effective_date, expiration_date, auto_renewal, renewal_notice_days,
                notice_deadline_date, payment_terms_json, health_score,
                executive_summary, status, model_trace_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                contract["id"],
                contract["title"],
                contract["filename"],
                contract["file_path"],
                contract["contract_type"],
                json.dumps(contract.get("parties", [])),
                contract.get("effective_date"),
                contract.get("expiration_date"),
                1 if contract.get("auto_renewal") else 0,
                contract.get("renewal_notice_days"),
                contract.get("notice_deadline_date"),
                json.dumps(contract.get("payment_terms", [])),
                int(contract.get("health_score", 70)),
                contract.get("executive_summary", ""),
                contract.get("status", "In Review"),
                json.dumps(contract.get("model_trace", {})),
                contract.get("created_at", ""),
            ),
        )

        conn.executemany(
            """
            INSERT OR REPLACE INTO chunks (id, contract_id, page_number, section_title, content, embedding_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    c["id"],
                    contract["id"],
                    int(c["page_number"]),
                    c.get("section_title", "General"),
                    c["content"],
                    json.dumps(c.get("embedding", [])),
                )
                for c in chunks
            ],
        )

        conn.executemany(
            """
            INSERT OR REPLACE INTO risks (
                id, contract_id, kind, pillar, severity, title, explanation,
                suggested_redline, source_page, source_quote, consensus_verified, consensus_note
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    r["id"],
                    contract["id"],
                    r["kind"],
                    r.get("pillar", "General"),
                    r["severity"],
                    r["title"],
                    r["explanation"],
                    r.get("suggested_redline", ""),
                    r.get("source_page"),
                    r.get("source_quote"),
                    1 if r.get("consensus_verified") else 0,
                    r.get("consensus_note", ""),
                )
                for r in risks
            ],
        )

        conn.executemany(
            """
            INSERT OR REPLACE INTO obligations (
                id, contract_id, owner, action_title, due_date, due_rule,
                recurrence, status, source_page, source_quote
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    o["id"],
                    contract["id"],
                    o["owner"],
                    o["action_title"],
                    o.get("due_date"),
                    o.get("due_rule", ""),
                    o.get("recurrence", "once"),
                    o.get("status", "pending"),
                    o.get("source_page"),
                    o.get("source_quote"),
                )
                for o in obligations
            ],
        )

        conn.executemany(
            """
            INSERT OR REPLACE INTO reminders (id, contract_id, obligation_id, trigger_date, message, channel, sent)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    rem["id"],
                    contract["id"],
                    rem.get("obligation_id"),
                    rem["trigger_date"],
                    rem["message"],
                    rem.get("channel", "in_app"),
                    1 if rem.get("sent") else 0,
                )
                for rem in reminders
            ],
        )


def list_contracts(db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return all contracts ordered newest first with summary counts."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM contracts ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            item = _hydrate_contract_row(row)
            cid = item["id"]
            item["risk_count"] = conn.execute(
                "SELECT COUNT(*) FROM risks WHERE contract_id = ?", (cid,)
            ).fetchone()[0]
            item["high_risk_count"] = conn.execute(
                "SELECT COUNT(*) FROM risks WHERE contract_id = ? AND severity = 'high'", (cid,)
            ).fetchone()[0]
            item["open_obligations"] = conn.execute(
                "SELECT COUNT(*) FROM obligations WHERE contract_id = ? AND status != 'completed'", (cid,)
            ).fetchone()[0]
            result.append(item)
        return result


def get_contract_detail(contract_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Load a contract along with its risks, obligations, reminders, and chunk count."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
        if row is None:
            return None
        contract = _hydrate_contract_row(row)
        contract["risks"] = [
            _hydrate_risk_row(r)
            for r in conn.execute("SELECT * FROM risks WHERE contract_id = ?", (contract_id,)).fetchall()
        ]
        contract["obligations"] = [
            dict(o)
            for o in conn.execute("SELECT * FROM obligations WHERE contract_id = ?", (contract_id,)).fetchall()
        ]
        contract["reminders"] = [
            _hydrate_reminder_row(rem)
            for rem in conn.execute(
                "SELECT * FROM reminders WHERE contract_id = ? ORDER BY trigger_date ASC", (contract_id,)
            ).fetchall()
        ]
        contract["chunks"] = [
            {
                "id": c["id"],
                "page_number": c["page_number"],
                "section_title": c["section_title"],
                "content": c["content"],
            }
            for c in conn.execute(
                "SELECT id, page_number, section_title, content FROM chunks WHERE contract_id = ? ORDER BY page_number ASC",
                (contract_id,),
            ).fetchall()
        ]
        return contract


def update_obligation_status(
    obligation_id: str, status: str, db_path: Path | str | None = None
) -> dict[str, Any] | None:
    """Update an obligation status and return the updated row."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("UPDATE obligations SET status = ? WHERE id = ?", (status, obligation_id))
        row = conn.execute("SELECT * FROM obligations WHERE id = ?", (obligation_id,)).fetchone()
        return dict(row) if row else None


def update_contract_status(
    contract_id: str, status: str, db_path: Path | str | None = None
) -> dict[str, Any] | None:
    """Update contract lifecycle stage (In Review, Negotiating, Active, Expiring Soon, Archived)."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("UPDATE contracts SET status = ? WHERE id = ?", (status, contract_id))
        row = conn.execute("SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
        return _hydrate_contract_row(row) if row else None


def get_playbook(db_path: Path | str | None = None) -> dict[str, Any]:
    """Load company legal playbook thresholds."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM playbook WHERE id = 1").fetchone()
        return {
            "max_notice_days": row["max_notice_days"],
            "require_liability_cap": bool(row["require_liability_cap"]),
            "require_dpa": bool(row["require_dpa"]),
            "require_termination_convenience": bool(row["require_termination_convenience"]),
            "max_renewal_uplift_pct": row["max_renewal_uplift_pct"],
        }


def save_playbook(policy: dict[str, Any], db_path: Path | str | None = None) -> dict[str, Any]:
    """Persist updated company legal playbook thresholds."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            UPDATE playbook
            SET max_notice_days = ?,
                require_liability_cap = ?,
                require_dpa = ?,
                require_termination_convenience = ?,
                max_renewal_uplift_pct = ?
            WHERE id = 1
            """,
            (
                int(policy.get("max_notice_days", 30)),
                1 if policy.get("require_liability_cap", True) else 0,
                1 if policy.get("require_dpa", True) else 0,
                1 if policy.get("require_termination_convenience", True) else 0,
                int(policy.get("max_renewal_uplift_pct", 5)),
            ),
        )
    return get_playbook(db_path)


def get_risk_by_id(risk_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    """Fetch a single risk item with parent contract metadata."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM risks WHERE id = ?", (risk_id,)).fetchone()
        if row is None:
            return None
        risk = _hydrate_risk_row(row)
        c_row = conn.execute(
            "SELECT id, title, parties_json FROM contracts WHERE id = ?", (risk["contract_id"],)
        ).fetchone()
        if c_row:
            risk["contract_title"] = c_row["title"]
            risk["parties"] = json.loads(c_row["parties_json"])
        return risk


def get_contract_chunks_with_embeddings(
    contract_id: str, db_path: Path | str | None = None
) -> list[dict[str, Any]]:
    """Return chunks with parsed embeddings for semantic clause alignment."""
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute(
            "SELECT id, contract_id, page_number, section_title, content, embedding_json FROM chunks WHERE contract_id = ? ORDER BY page_number ASC",
            (contract_id,),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "contract_id": r["contract_id"],
                "page_number": r["page_number"],
                "section_title": r["section_title"],
                "content": r["content"],
                "embedding": json.loads(r["embedding_json"]),
            }
            for r in rows
        ]


def hybrid_search_chunks(
    query: str,
    query_embedding: list[float] | None,
    contract_id: str | None = None,
    top_k: int = 12,
    db_path: Path | str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top candidate chunks using cosine vector similarity + keyword overlap."""
    init_db(db_path)
    query_terms = _tokenize(query)
    with get_connection(db_path) as conn:
        if contract_id:
            rows = conn.execute(
                """
                SELECT ch.*, c.title AS contract_title
                FROM chunks ch JOIN contracts c ON ch.contract_id = c.id
                WHERE ch.contract_id = ?
                """,
                (contract_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT ch.*, c.title AS contract_title
                FROM chunks ch JOIN contracts c ON ch.contract_id = c.id
                """
            ).fetchall()

    scored: list[dict[str, Any]] = []
    for row in rows:
        content = row["content"]
        vec_score = 0.0
        if query_embedding:
            emb = json.loads(row["embedding_json"])
            if emb:
                vec_score = _cosine_similarity(query_embedding, emb)
        kw_score = _keyword_overlap_score(query_terms, content)
        combined = (0.72 * vec_score + 0.28 * kw_score) if query_embedding else kw_score
        scored.append(
            {
                "id": row["id"],
                "contract_id": row["contract_id"],
                "contract_title": row["contract_title"],
                "page_number": row["page_number"],
                "section_title": row["section_title"],
                "content": content,
                "score": round(combined, 4),
            }
        )

    scored.sort(key=lambda item: item["score"], reverse=True)
    return scored[:top_k]


def list_due_reminders(up_to_date: str | None = None, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    """Return reminders scheduled on or before up_to_date (defaults to 30 days ahead)."""
    init_db(db_path)
    cutoff = up_to_date or date.fromordinal(date.today().toordinal() + 30).isoformat()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT r.*, c.title AS contract_title
            FROM reminders r JOIN contracts c ON r.contract_id = c.id
            WHERE r.trigger_date <= ?
            ORDER BY r.trigger_date ASC
            """,
            (cutoff,),
        ).fetchall()
        return [_hydrate_reminder_row(r, include_title=True) for r in rows]


def mark_reminders_sent(reminder_ids: list[str], db_path: Path | str | None = None) -> None:
    """Mark triggered reminders as sent."""
    if not reminder_ids:
        return
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.executemany("UPDATE reminders SET sent = 1 WHERE id = ?", [(rid,) for rid in reminder_ids])


def get_portfolio_snapshot(db_path: Path | str | None = None) -> dict[str, Any]:
    """Compute live portfolio metrics and structured rows for SQL-routed chat queries."""
    contracts = list_contracts(db_path)
    today = date.today()
    renewals_30d = []
    for c in contracts:
        target = c.get("notice_deadline_date") or c.get("expiration_date")
        if target:
            try:
                delta = (date.fromisoformat(target) - today).days
                if 0 <= delta <= 30:
                    renewals_30d.append({"id": c["id"], "title": c["title"], "deadline": target, "days_left": delta})
            except ValueError:
                pass

    with get_connection(db_path) as conn:
        all_obligations = [
            dict(r)
            for r in conn.execute(
                """
                SELECT o.*, c.title AS contract_title
                FROM obligations o JOIN contracts c ON o.contract_id = c.id
                ORDER BY COALESCE(o.due_date, '9999-12-31') ASC
                """
            ).fetchall()
        ]
        open_obligations = [o for o in all_obligations if o["status"] != "completed"]
        all_risks = [
            dict(r)
            for r in conn.execute(
                """
                SELECT r.severity, r.kind, r.pillar, r.title, r.source_page, c.title AS contract_title
                FROM risks r JOIN contracts c ON r.contract_id = c.id
                """
            ).fetchall()
        ]

    avg_score = round(sum(c["health_score"] for c in contracts) / len(contracts)) if contracts else 100
    return {
        "total_contracts": len(contracts),
        "avg_health_score": avg_score,
        "renewals_next_30_days": renewals_30d,
        "open_obligations_count": len(open_obligations),
        "open_obligations": open_obligations,
        "all_obligations": all_obligations,
        "contracts_summary": [
            {
                "id": c["id"],
                "title": c["title"],
                "type": c["contract_type"],
                "health_score": c["health_score"],
                "effective_date": c["effective_date"],
                "expiration_date": c["expiration_date"],
                "auto_renewal": c["auto_renewal"],
                "notice_deadline_date": c["notice_deadline_date"],
                "payment_terms": c["payment_terms"],
            }
            for c in contracts
        ],
        "risks_summary": all_risks,
    }


def _hydrate_contract_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "filename": row["filename"],
        "file_path": row["file_path"],
        "contract_type": row["contract_type"],
        "parties": json.loads(row["parties_json"]),
        "effective_date": row["effective_date"],
        "expiration_date": row["expiration_date"],
        "auto_renewal": bool(row["auto_renewal"]),
        "renewal_notice_days": row["renewal_notice_days"],
        "notice_deadline_date": row["notice_deadline_date"],
        "payment_terms": json.loads(row["payment_terms_json"]),
        "health_score": row["health_score"],
        "executive_summary": row["executive_summary"],
        "status": row["status"] if "status" in row.keys() else "In Review",
        "model_trace": json.loads(row["model_trace_json"] or "{}"),
        "created_at": row["created_at"],
    }


def _hydrate_risk_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "contract_id": row["contract_id"],
        "kind": row["kind"],
        "pillar": row["pillar"],
        "severity": row["severity"],
        "title": row["title"],
        "explanation": row["explanation"],
        "suggested_redline": row["suggested_redline"],
        "source_page": row["source_page"],
        "source_quote": row["source_quote"],
        "consensus_verified": bool(row["consensus_verified"]),
        "consensus_note": row["consensus_note"],
    }


def _hydrate_reminder_row(row: sqlite3.Row, include_title: bool = False) -> dict[str, Any]:
    item = {
        "id": row["id"],
        "contract_id": row["contract_id"],
        "obligation_id": row["obligation_id"],
        "trigger_date": row["trigger_date"],
        "message": row["message"],
        "channel": row["channel"],
        "sent": bool(row["sent"]),
    }
    if include_title:
        item["contract_title"] = row["contract_title"]
    return item


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower()))


def _keyword_overlap_score(query_terms: set[str], content: str) -> float:
    if not query_terms:
        return 0.0
    doc_terms = _tokenize(content)
    if not doc_terms:
        return 0.0
    overlap = len(query_terms & doc_terms)
    return overlap / math.sqrt(len(query_terms) * max(1, min(len(doc_terms), 40)))


def _cosine_similarity(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)
