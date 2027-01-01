"""SQLite + Supabase (PostgREST) persistence and hybrid vector + keyword retrieval for ContractLens."""

from __future__ import annotations

import base64
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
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
    if _use_supabase(db_path):
        try:
            return _sb_init_db()
        except Exception as exc:
            _sb_mark_failed(exc)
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
                created_at TEXT NOT NULL,
                user_id TEXT NOT NULL DEFAULT 'demo'
            );

            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE, expires_at TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT ''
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
        if "user_id" not in cols:
            conn.execute("ALTER TABLE contracts ADD COLUMN user_id TEXT NOT NULL DEFAULT 'demo'")
        conn.execute("CREATE INDEX IF NOT EXISTS contracts_user_idx ON contracts(user_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS sessions_token_idx ON sessions(token_hash)")
        conn.execute("INSERT OR IGNORE INTO playbook (id) VALUES (1)")


DEMO_OWNER = "demo"

def _visible(owner_id: str | None, contract_owner: Any) -> bool:
    """owner_id None = internal/unscoped. Otherwise own + demo (null=legacy demo)."""
    if owner_id is None:
        return True
    owner = contract_owner or DEMO_OWNER
    return owner == DEMO_OWNER or owner == owner_id

def _own(owner_id: str | None, contract_owner: Any) -> bool:
    if owner_id is None:
        return True
    return (contract_owner or DEMO_OWNER) == owner_id and owner_id != DEMO_OWNER

def save_contract_bundle(
    contract: dict[str, Any],
    chunks: list[dict[str, Any]],
    risks: list[dict[str, Any]],
    obligations: list[dict[str, Any]],
    reminders: list[dict[str, Any]],
    db_path: Path | str | None = None,
) -> None:
    """Persist a fully analyzed contract and all extracted artifacts atomically."""
    if _use_supabase(db_path):
        try:
            return _sb_save_contract_bundle(contract, chunks, risks, obligations, reminders)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO contracts (
                id, title, filename, file_path, contract_type, parties_json,
                effective_date, expiration_date, auto_renewal, renewal_notice_days,
                notice_deadline_date, payment_terms_json, health_score,
                executive_summary, status, model_trace_json, created_at, user_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                contract.get("user_id") or DEMO_OWNER,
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


def list_contracts(db_path: Path | str | None = None, owner_id: str | None = None) -> list[dict[str, Any]]:
    """Return all contracts ordered newest first with summary counts."""
    if _use_supabase(db_path):
        try:
            return _sb_list_contracts(owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT * FROM contracts ORDER BY created_at DESC").fetchall()
        result = []
        for row in rows:
            if not _visible(owner_id, row["user_id"] if "user_id" in row.keys() else None):
                continue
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


def get_contract_detail(contract_id: str, db_path: Path | str | None = None, owner_id: str | None = None) -> dict[str, Any] | None:
    """Load a contract along with its risks, obligations, reminders, and chunk count."""
    if _use_supabase(db_path):
        try:
            return _sb_get_contract_detail(contract_id, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
        if row is None or not _visible(owner_id, row["user_id"] if "user_id" in row.keys() else None):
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
    obligation_id: str, status: str, db_path: Path | str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    """Update an obligation status and return the updated row."""
    if _use_supabase(db_path):
        try:
            return _sb_update_obligation_status(obligation_id, status, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        if owner_id is not None:
            own = conn.execute(
                "SELECT c.user_id FROM obligations o JOIN contracts c ON o.contract_id=c.id WHERE o.id=?",
                (obligation_id,)).fetchone()
            if not own or not _own(owner_id, own[0]):
                return None
        conn.execute("UPDATE obligations SET status = ? WHERE id = ?", (status, obligation_id))
        row = conn.execute("SELECT * FROM obligations WHERE id = ?", (obligation_id,)).fetchone()
        return dict(row) if row else None


def update_contract_status(
    contract_id: str, status: str, db_path: Path | str | None = None,
    owner_id: str | None = None,
) -> dict[str, Any] | None:
    """Update contract lifecycle stage (In Review, Negotiating, Active, Expiring Soon, Archived)."""
    if _use_supabase(db_path):
        try:
            return _sb_update_contract_status(contract_id, status, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        if owner_id is not None:
            own = conn.execute("SELECT user_id FROM contracts WHERE id=?", (contract_id,)).fetchone()
            if not own or not _own(owner_id, own[0]):
                return None
        conn.execute("UPDATE contracts SET status = ? WHERE id = ?", (status, contract_id))
        row = conn.execute("SELECT * FROM contracts WHERE id = ?", (contract_id,)).fetchone()
        return _hydrate_contract_row(row) if row else None


def get_playbook(db_path: Path | str | None = None) -> dict[str, Any]:
    """Load company legal playbook thresholds."""
    if _use_supabase(db_path):
        try:
            return _sb_get_playbook()
        except Exception as exc:
            _sb_mark_failed(exc)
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
    if _use_supabase(db_path):
        try:
            return _sb_save_playbook(policy)
        except Exception as exc:
            _sb_mark_failed(exc)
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


def get_risk_by_id(risk_id: str, db_path: Path | str | None = None, owner_id: str | None = None) -> dict[str, Any] | None:
    """Fetch a single risk item with parent contract metadata."""
    if _use_supabase(db_path):
        try:
            return _sb_get_risk_by_id(risk_id, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM risks WHERE id = ?", (risk_id,)).fetchone()
        if row is None:
            return None
        risk = _hydrate_risk_row(row)
        c_row = conn.execute(
            "SELECT id, title, parties_json, user_id FROM contracts WHERE id = ?", (risk["contract_id"],)
        ).fetchone()
        if c_row and not _visible(owner_id, c_row["user_id"]):
            return None
        if c_row:
            risk["contract_title"] = c_row["title"]
            risk["parties"] = json.loads(c_row["parties_json"])
        return risk


def get_contract_chunks_with_embeddings(
    contract_id: str, db_path: Path | str | None = None, owner_id: str | None = None
) -> list[dict[str, Any]]:
    """Return chunks with parsed embeddings for semantic clause alignment."""
    if _use_supabase(db_path):
        try:
            return _sb_get_contract_chunks_with_embeddings(contract_id, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        if owner_id is not None:
            own = conn.execute("SELECT user_id FROM contracts WHERE id=?", (contract_id,)).fetchone()
            if not own or not _visible(owner_id, own[0]):
                return []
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
    owner_id: str | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top candidate chunks using cosine vector similarity + keyword overlap."""
    if _use_supabase(db_path):
        try:
            return _sb_hybrid_search_chunks(query, query_embedding, contract_id, top_k, owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    query_terms = _tokenize(query)
    with get_connection(db_path) as conn:
        if contract_id:
            rows = conn.execute(
                """
                SELECT ch.*, c.title AS contract_title, c.user_id AS contract_owner
                FROM chunks ch JOIN contracts c ON ch.contract_id = c.id
                WHERE ch.contract_id = ?
                """,
                (contract_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT ch.*, c.title AS contract_title, c.user_id AS contract_owner
                FROM chunks ch JOIN contracts c ON ch.contract_id = c.id
                """
            ).fetchall()

    scored: list[dict[str, Any]] = []
    for row in rows:
        if not _visible(owner_id, row["contract_owner"]):
            continue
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


def list_due_reminders(up_to_date: str | None = None, db_path: Path | str | None = None, owner_id: str | None = None, include_demo: bool = True) -> list[dict[str, Any]]:
    """Return reminders scheduled on or before up_to_date (defaults to 30 days ahead)."""
    if _use_supabase(db_path):
        try:
            return _sb_list_due_reminders(up_to_date, owner_id, include_demo)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    cutoff = up_to_date or date.fromordinal(date.today().toordinal() + 30).isoformat()
    with get_connection(db_path) as conn:
        rows = conn.execute(
            """
            SELECT r.*, c.title AS contract_title, c.user_id AS contract_owner
            FROM reminders r JOIN contracts c ON r.contract_id = c.id
            WHERE r.trigger_date <= ?
            ORDER BY r.trigger_date ASC
            """,
            (cutoff,),
        ).fetchall()
        return [_hydrate_reminder_row(r, include_title=True) for r in rows
                if _visible(owner_id, r["contract_owner"])
                and (include_demo or _own(owner_id, r["contract_owner"]))]


def mark_reminders_sent(reminder_ids: list[str], db_path: Path | str | None = None) -> None:
    """Mark triggered reminders as sent."""
    if _use_supabase(db_path):
        try:
            return _sb_mark_reminders_sent(reminder_ids)
        except Exception as exc:
            _sb_mark_failed(exc)
    if not reminder_ids:
        return
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.executemany("UPDATE reminders SET sent = 1 WHERE id = ?", [(rid,) for rid in reminder_ids])


def get_portfolio_snapshot(db_path: Path | str | None = None, owner_id: str | None = None) -> dict[str, Any]:
    """Compute live portfolio metrics and structured rows for SQL-routed chat queries."""
    if _use_supabase(db_path):
        try:
            return _sb_get_portfolio_snapshot(owner_id)
        except Exception as exc:
            _sb_mark_failed(exc)
    contracts = list_contracts(db_path, owner_id=owner_id)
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
        visible_ids = {c["id"] for c in contracts}
        all_obligations = [o for o in all_obligations if o["contract_id"] in visible_ids]
        open_obligations = [o for o in all_obligations if o["status"] != "completed"]
        all_risks = [
            dict(r)
            for r in conn.execute(
                """
                SELECT r.contract_id, r.severity, r.kind, r.pillar, r.title, r.source_page, c.title AS contract_title
                FROM risks r JOIN contracts c ON r.contract_id = c.id
                """
            ).fetchall()
        ]

    all_risks = [r for r in all_risks if r["contract_id"] in visible_ids]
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


def _json_field(row: Any, json_key: str, plain_key: str, default: Any) -> Any:
    keys = row.keys()
    if plain_key in keys and row[plain_key] is not None:
        return row[plain_key]
    if json_key in keys and row[json_key]:
        return json.loads(row[json_key])
    return default


def _hydrate_contract_row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"], "title": row["title"], "filename": row["filename"],
        "file_path": row["file_path"], "contract_type": row["contract_type"],
        "parties": _json_field(row, "parties_json", "parties", []),
        "effective_date": row["effective_date"], "expiration_date": row["expiration_date"],
        "auto_renewal": bool(row["auto_renewal"]),
        "renewal_notice_days": row["renewal_notice_days"],
        "notice_deadline_date": row["notice_deadline_date"],
        "payment_terms": _json_field(row, "payment_terms_json", "payment_terms", []),
        "health_score": row["health_score"], "executive_summary": row["executive_summary"],
        "status": row["status"] if "status" in row.keys() else "In Review",
        "model_trace": _json_field(row, "model_trace_json", "model_trace", {}),
        "created_at": row["created_at"],
        "user_id": (row["user_id"] if "user_id" in row.keys() else None) or DEMO_OWNER,
        "is_demo": ((row["user_id"] if "user_id" in row.keys() else None) or DEMO_OWNER) == DEMO_OWNER,
    }


def _hydrate_risk_row(row: Any) -> dict[str, Any]:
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


def _hydrate_reminder_row(row: Any, include_title: bool = False) -> dict[str, Any]:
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


# ---------------- Supabase (PostgREST) backend ----------------
# Active only when SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY are set and no
# explicit db_path is passed (tests/local always use SQLite). Any failure
# falls back to SQLite for that call, with a short cooldown so a down
# Supabase does not slow every request. No user/auth scoping exists in
# ContractLens today (single shared workspace) and none is added here.
_SB_FAILED_UNTIL = 0.0
_SB_LAST_ERROR: dict[str, Any] | None = None

def _clean_env(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1].strip()
    return value

def _sb_config() -> tuple[str, str] | None:
    url = _clean_env(os.getenv("SUPABASE_URL", "")).rstrip("/")
    # Accept a dashboard/project URL pasted by mistake: keep scheme+host only
    # when the host is a Supabase project host.
    if ".supabase.co" in url:
        parsed = urllib.parse.urlparse(url if "://" in url else "https://" + url)
        if parsed.netloc:
            url = f"{parsed.scheme or 'https'}://{parsed.netloc}"
    key = _clean_env(os.getenv("SUPABASE_SERVICE_ROLE_KEY", ""))
    return (url, key) if url and key else None

def _sb_key_kind(key: str) -> str:
    """Classify key type without revealing it (for safe health diagnostics)."""
    if key.startswith("sb_secret_"):
        return "secret"
    if key.startswith("sb_publishable_"):
        return "publishable-wrong-key"
    parts = key.split(".")
    if len(parts) == 3:
        try:
            payload = parts[1] + "=" * (-len(parts[1]) % 4)
            claims = json.loads(base64.urlsafe_b64decode(payload))
            role = claims.get("role")
            if role == "service_role":
                return "service_role"
            if role == "anon":
                return "anon-wrong-key"
            return "jwt-other-role"
        except Exception:
            return "jwt-unreadable"
    return "unknown-format"

def _sb_record_error(exc: Exception) -> None:
    global _SB_LAST_ERROR
    cfg = _sb_config()
    key = cfg[1] if cfg else ""
    status = getattr(exc, "code", None)
    code = message = hint = ""
    if isinstance(exc, urllib.error.HTTPError):
        try:
            body = exc.read().decode("utf-8", "replace")
            data = json.loads(body) if body else {}
            if isinstance(data, dict):
                code = str(data.get("code") or "")
                message = str(data.get("message") or "")
                hint = str(data.get("hint") or data.get("details") or "")
        except Exception:
            pass
    text = f"{code} {message} {hint}".lower()
    cfg_url = cfg[0] if cfg else ""
    if not cfg_url.startswith(("https://", "http://")):
        category = "invalid_supabase_url_must_be_https_project_url"
    elif key and _sb_key_kind(key).endswith("wrong-key"):
        category = "wrong_key_type_use_secret_or_service_role"
    elif status in (401, 403) or "42501" in text or "row-level security" in text or "permission denied" in text:
        category = "auth_or_rls"
    elif status == 404 or "pgrst205" in text or "could not find the table" in text or "schema cache" in text:
        category = "table_missing_or_schema_cache"
    elif status and status >= 400:
        category = "postgrest_error"
    else:
        category = "network_or_unreachable"
    def clean(v: str) -> str:
        if key:
            v = v.replace(key, "[redacted]")
        return v[:200]
    reason = ""
    if not isinstance(exc, urllib.error.HTTPError):
        reason = clean(f"{type(exc).__name__}: {getattr(exc, 'reason', exc)}")
    _SB_LAST_ERROR = {"status": status, "code": clean(code), "category": category,
                      "message": clean(message), "hint": clean(hint), "reason": reason}

def _use_supabase(db_path: Path | str | None = None) -> bool:
    return db_path is None and _sb_config() is not None and time.time() >= _SB_FAILED_UNTIL

def _sb_mark_failed(exc: Exception | None = None) -> None:
    global _SB_FAILED_UNTIL
    if exc is not None:
        _sb_record_error(exc)
    _SB_FAILED_UNTIL = time.time() + 60

_SB_SCHEMA_CACHE: dict[str, Any] = {"at": 0.0, "user_id": None, "auth": None}

def _sb_schema_probe() -> dict[str, Any]:
    """Detect whether auth migration SQL has been run (cached 30s)."""
    if time.time() - _SB_SCHEMA_CACHE["at"] < 30 and _SB_SCHEMA_CACHE["user_id"] is not None:
        return _SB_SCHEMA_CACHE
    result = {"at": time.time(), "user_id": False, "auth": False}
    try:
        _sb_request("GET", "cl_contracts", {"select": "user_id", "limit": "1"})
        result["user_id"] = True
    except Exception:
        pass
    try:
        _sb_request("GET", "cl_users", {"select": "id", "limit": "1"})
        _sb_request("GET", "cl_sessions", {"select": "id", "limit": "1"})
        result["auth"] = True
    except Exception:
        pass
    _SB_SCHEMA_CACHE.update(result)
    return _SB_SCHEMA_CACHE

def _sb_has_user_id() -> bool:
    return bool(_sb_schema_probe()["user_id"])

def _sb_has_auth() -> bool:
    return bool(_sb_schema_probe()["auth"])

def database_status() -> dict[str, Any]:
    """Safe status for /api/health: backend name only, never keys/URL host secrets."""
    cfg = _sb_config()
    if cfg is None:
        return {"database": "sqlite", "supabase_configured": False,
                "auth_ready": True, "auth_schema": "sqlite"}
    base = {"supabase_configured": True, "supabase_key_kind": _sb_key_kind(cfg[1])}
    if time.time() < _SB_FAILED_UNTIL:
        return {"database": "sqlite-fallback", **base, "supabase_error": _SB_LAST_ERROR}
    try:
        _sb_request("GET", "cl_playbook", {"select": "id", "limit": "1"})
        probe = _sb_schema_probe()
        ready = bool(probe["user_id"] and probe["auth"])
        return {"database": "supabase", **base, "auth_ready": ready,
                "auth_schema": "ready" if ready else "missing_run_auth_migration_sql"}
    except Exception as exc:
        _sb_mark_failed(exc)
        return {"database": "sqlite-fallback", **base, "supabase_error": _SB_LAST_ERROR}

def _sb_request(method: str, table: str, query: dict[str, str] | None = None, body: Any = None) -> Any:
    cfg = _sb_config()
    if cfg is None:
        raise RuntimeError("Supabase not configured")
    url, key = cfg
    qs = ("?" + urllib.parse.urlencode(query)) if query else ""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{url}/rest/v1/{table}{qs}", data=data, method=method)
    req.add_header("apikey", key)
    # New sb_secret_/sb_publishable_ keys are opaque, not JWTs: Supabase
    # expects them in apikey only. Legacy service_role/anon JWTs go in both.
    if not key.startswith("sb_"):
        req.add_header("Authorization", f"Bearer {key}")
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "ContractLens/1.0 (server)")
    req.add_header("Accept-Profile", "public")
    if method in ("POST", "PATCH", "DELETE"):
        req.add_header("Content-Profile", "public")
    if method == "POST":
        req.add_header("Prefer", "resolution=merge-duplicates,return=representation")
    elif method in ("PATCH", "DELETE"):
        req.add_header("Prefer", "return=representation")
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode()
        return json.loads(raw) if raw else []

def _sb_select(table: str, query: dict[str, str] | None = None) -> list[dict[str, Any]]:
    q = {"select": "*"}
    q.update(query or {})
    rows = _sb_request("GET", table, q)
    return rows if isinstance(rows, list) else []

def _sb_upsert(table: str, rows: list[dict[str, Any]]) -> None:
    if rows:
        _sb_request("POST", table, body=rows)

def _sb_patch(table: str, row_id: Any, patch: dict[str, Any]) -> dict[str, Any] | None:
    rows = _sb_request("PATCH", table, {"id": f"eq.{row_id}"}, patch)
    return rows[0] if isinstance(rows, list) and rows else None

def _sb_init_db() -> None:
    rows = _sb_select("cl_playbook", {"id": "eq.1"})
    if not rows:
        _sb_upsert("cl_playbook", [{"id": 1}])

def _contract_sb_row(c: dict[str, Any]) -> dict[str, Any]:
    return {"id": c["id"], "title": c["title"], "filename": c["filename"], "file_path": c["file_path"],
        "contract_type": c["contract_type"], "parties": c.get("parties", []),
        "effective_date": c.get("effective_date"), "expiration_date": c.get("expiration_date"),
        "auto_renewal": bool(c.get("auto_renewal")), "renewal_notice_days": c.get("renewal_notice_days"),
        "notice_deadline_date": c.get("notice_deadline_date"), "payment_terms": c.get("payment_terms", []),
        "health_score": int(c.get("health_score", 70)), "executive_summary": c.get("executive_summary", ""),
        "status": c.get("status", "In Review"), "model_trace": c.get("model_trace", {}),
        "created_at": c.get("created_at", ""),
        **({"user_id": c.get("user_id") or DEMO_OWNER} if _sb_has_user_id() else {})}

def _sb_save_contract_bundle(contract, chunks, risks, obligations, reminders) -> None:
    _sb_upsert("cl_contracts", [_contract_sb_row(contract)])
    _sb_upsert("cl_chunks", [{"id": c["id"], "contract_id": contract["id"], "page_number": int(c["page_number"]),
        "section_title": c.get("section_title", "General"), "content": c["content"],
        "embedding": c.get("embedding", [])} for c in chunks])
    _sb_upsert("cl_risks", [{"id": r["id"], "contract_id": contract["id"], "kind": r["kind"],
        "pillar": r.get("pillar", "General"), "severity": r["severity"], "title": r["title"],
        "explanation": r["explanation"], "suggested_redline": r.get("suggested_redline", ""),
        "source_page": r.get("source_page"), "source_quote": r.get("source_quote"),
        "consensus_verified": bool(r.get("consensus_verified")),
        "consensus_note": r.get("consensus_note", "")} for r in risks])
    _sb_upsert("cl_obligations", [{"id": o["id"], "contract_id": contract["id"], "owner": o["owner"],
        "action_title": o["action_title"], "due_date": o.get("due_date"), "due_rule": o.get("due_rule", ""),
        "recurrence": o.get("recurrence", "once"), "status": o.get("status", "pending"),
        "source_page": o.get("source_page"), "source_quote": o.get("source_quote")} for o in obligations])
    _sb_upsert("cl_reminders", [{"id": r["id"], "contract_id": contract["id"],
        "obligation_id": r.get("obligation_id"), "trigger_date": r["trigger_date"], "message": r["message"],
        "channel": r.get("channel", "in_app"), "sent": bool(r.get("sent"))} for r in reminders])

def _sb_list_contracts(owner_id: str | None = None) -> list[dict[str, Any]]:
    contracts = [_hydrate_contract_row(r) for r in _sb_select("cl_contracts", {"order": "created_at.desc"}) if _visible(owner_id, r.get("user_id"))]
    risks = _sb_select("cl_risks", {"select": "contract_id,severity"})
    obs = _sb_select("cl_obligations", {"select": "contract_id,status"})
    for item in contracts:
        cid = item["id"]
        item["risk_count"] = sum(1 for r in risks if r["contract_id"] == cid)
        item["high_risk_count"] = sum(1 for r in risks if r["contract_id"] == cid and r["severity"] == "high")
        item["open_obligations"] = sum(1 for o in obs if o["contract_id"] == cid and o["status"] != "completed")
    return contracts

def _sb_get_contract_detail(contract_id: str, owner_id: str | None = None) -> dict[str, Any] | None:
    rows = _sb_select("cl_contracts", {"id": f"eq.{contract_id}"})
    if not rows or not _visible(owner_id, rows[0].get("user_id")):
        return None
    contract = _hydrate_contract_row(rows[0])
    contract["risks"] = [_hydrate_risk_row(r) for r in _sb_select("cl_risks", {"contract_id": f"eq.{contract_id}"})]
    contract["obligations"] = _sb_select("cl_obligations", {"contract_id": f"eq.{contract_id}"})
    contract["reminders"] = [_hydrate_reminder_row(r) for r in _sb_select(
        "cl_reminders", {"contract_id": f"eq.{contract_id}", "order": "trigger_date.asc"})]
    contract["chunks"] = [{"id": c["id"], "page_number": c["page_number"],
        "section_title": c["section_title"], "content": c["content"]} for c in _sb_select(
        "cl_chunks", {"contract_id": f"eq.{contract_id}", "order": "page_number.asc",
                      "select": "id,page_number,section_title,content"})]
    return contract

def _sb_contract_owner(contract_id: str) -> str | None:
    if not _sb_has_user_id():
        rows = _sb_select("cl_contracts", {"id": f"eq.{contract_id}", "select": "id"})
        return DEMO_OWNER if rows else None
    rows = _sb_select("cl_contracts", {"id": f"eq.{contract_id}", "select": "id,user_id"})
    return (rows[0].get("user_id") or DEMO_OWNER) if rows else None

def _sb_update_obligation_status(obligation_id: str, status: str, owner_id: str | None = None):
    if owner_id is not None:
        rows = _sb_select("cl_obligations", {"id": f"eq.{obligation_id}", "select": "id,contract_id"})
        if not rows or not _own(owner_id, _sb_contract_owner(rows[0]["contract_id"])):
            return None
    return _sb_patch("cl_obligations", obligation_id, {"status": status})

def _sb_update_contract_status(contract_id: str, status: str, owner_id: str | None = None):
    if owner_id is not None and not _own(owner_id, _sb_contract_owner(contract_id)):
        return None
    row = _sb_patch("cl_contracts", contract_id, {"status": status})
    return _hydrate_contract_row(row) if row else None

def _sb_get_playbook() -> dict[str, Any]:
    _sb_init_db()
    row = _sb_select("cl_playbook", {"id": "eq.1"})[0]
    return {"max_notice_days": row["max_notice_days"], "require_liability_cap": bool(row["require_liability_cap"]),
        "require_dpa": bool(row["require_dpa"]),
        "require_termination_convenience": bool(row["require_termination_convenience"]),
        "max_renewal_uplift_pct": row["max_renewal_uplift_pct"]}

def _sb_save_playbook(policy: dict[str, Any]) -> dict[str, Any]:
    _sb_upsert("cl_playbook", [{"id": 1, "max_notice_days": int(policy.get("max_notice_days", 30)),
        "require_liability_cap": bool(policy.get("require_liability_cap", True)),
        "require_dpa": bool(policy.get("require_dpa", True)),
        "require_termination_convenience": bool(policy.get("require_termination_convenience", True)),
        "max_renewal_uplift_pct": int(policy.get("max_renewal_uplift_pct", 5))}])
    return _sb_get_playbook()

def _sb_get_risk_by_id(risk_id: str, owner_id: str | None = None):
    rows = _sb_select("cl_risks", {"id": f"eq.{risk_id}"})
    if not rows or not _visible(owner_id, _sb_contract_owner(rows[0]["contract_id"])):
        return None
    risk = _hydrate_risk_row(rows[0])
    c = _sb_select("cl_contracts", {"id": f"eq.{risk['contract_id']}", "select": "id,title,parties"})
    if c:
        risk["contract_title"] = c[0]["title"]; risk["parties"] = c[0]["parties"]
    return risk

def _sb_get_contract_chunks_with_embeddings(contract_id: str, owner_id: str | None = None):
    if owner_id is not None and not _visible(owner_id, _sb_contract_owner(contract_id)):
        return []
    return [{"id": r["id"], "contract_id": r["contract_id"], "page_number": r["page_number"],
        "section_title": r["section_title"], "content": r["content"],
        "embedding": r.get("embedding") or []} for r in _sb_select(
        "cl_chunks", {"contract_id": f"eq.{contract_id}", "order": "page_number.asc"})]

def _sb_hybrid_search_chunks(query, query_embedding, contract_id, top_k, owner_id=None):
    _sel = "id,title,user_id" if _sb_has_user_id() else "id,title"
    visible = {c["id"]: c["title"] for c in _sb_select("cl_contracts", {"select": _sel})
               if _visible(owner_id, c.get("user_id"))}
    titles = visible
    q = {"contract_id": f"eq.{contract_id}"} if contract_id else {}
    rows = _sb_select("cl_chunks", q)
    terms = _tokenize(query); scored = []
    for row in rows:
        if row["contract_id"] not in titles:
            continue
        vec = _cosine_similarity(query_embedding, row.get("embedding") or []) if query_embedding else 0.0
        kw = _keyword_overlap_score(terms, row["content"])
        combined = (0.72 * vec + 0.28 * kw) if query_embedding else kw
        scored.append({"id": row["id"], "contract_id": row["contract_id"],
            "contract_title": titles.get(row["contract_id"], ""), "page_number": row["page_number"],
            "section_title": row["section_title"], "content": row["content"], "score": round(combined, 4)})
    scored.sort(key=lambda i: i["score"], reverse=True)
    return scored[:top_k]

def _sb_list_due_reminders(up_to_date, owner_id=None, include_demo=True):
    cutoff = up_to_date or date.fromordinal(date.today().toordinal() + 30).isoformat()
    _sel = "id,title,user_id" if _sb_has_user_id() else "id,title"
    owners = {c["id"]: (c.get("user_id") or DEMO_OWNER) for c in _sb_select("cl_contracts", {"select": _sel})}
    titles = {c["id"]: c["title"] for c in _sb_select("cl_contracts", {"select": "id,title"})
              if _visible(owner_id, owners.get(c["id"]))
              and (include_demo or _own(owner_id, owners.get(c["id"])))}
    rows = _sb_select("cl_reminders", {"trigger_date": f"lte.{cutoff}", "order": "trigger_date.asc"})
    out = []
    for r in rows:
        if r["contract_id"] not in titles:
            continue
        item = _hydrate_reminder_row(r); item["contract_title"] = titles.get(r["contract_id"], ""); out.append(item)
    return out

def _sb_mark_reminders_sent(reminder_ids) -> None:
    for rid in reminder_ids or []:
        _sb_patch("cl_reminders", rid, {"sent": True})

def _sb_get_portfolio_snapshot(owner_id: str | None = None) -> dict[str, Any]:
    contracts = _sb_list_contracts(owner_id); today = date.today(); renewals = []
    for c in contracts:
        target = c.get("notice_deadline_date") or c.get("expiration_date")
        if target:
            try:
                delta = (date.fromisoformat(target) - today).days
                if 0 <= delta <= 30:
                    renewals.append({"id": c["id"], "title": c["title"], "deadline": target, "days_left": delta})
            except ValueError:
                pass
    titles = {c["id"]: c["title"] for c in contracts}
    all_ob = sorted((o for o in _sb_select("cl_obligations") if o["contract_id"] in titles),
                    key=lambda o: o.get("due_date") or "9999-12-31")
    for o in all_ob: o["contract_title"] = titles.get(o["contract_id"], "")
    open_ob = [o for o in all_ob if o["status"] != "completed"]
    risks = [{"severity": r["severity"], "kind": r["kind"], "pillar": r["pillar"], "title": r["title"],
        "source_page": r.get("source_page"), "contract_title": titles.get(r["contract_id"], "")}
        for r in _sb_select("cl_risks") if r["contract_id"] in titles]
    return {"total_contracts": len(contracts),
        "avg_health_score": round(sum(c["health_score"] for c in contracts) / len(contracts)) if contracts else 100,
        "renewals_next_30_days": renewals, "open_obligations_count": len(open_ob),
        "open_obligations": open_ob, "all_obligations": all_ob,
        "contracts_summary": [{"id": c["id"], "title": c["title"], "type": c["contract_type"],
            "health_score": c["health_score"], "effective_date": c["effective_date"],
            "expiration_date": c["expiration_date"], "auto_renewal": c["auto_renewal"],
            "notice_deadline_date": c["notice_deadline_date"], "payment_terms": c["payment_terms"]}
            for c in contracts], "risks_summary": risks}

def delete_contract(contract_id: str, db_path: Path | str | None = None,
                    owner_id: str | None = None) -> bool:
    if _use_supabase(db_path):
        try:
            if owner_id is not None and not _own(owner_id, _sb_contract_owner(contract_id)):
                return False
            rows = _sb_request("DELETE", "cl_contracts", {"id": f"eq.{contract_id}"})
            return bool(rows)
        except Exception as exc:
            _sb_mark_failed(exc)
    init_db(db_path)
    with get_connection(db_path) as conn:
        if owner_id is not None:
            cur = conn.execute("DELETE FROM contracts WHERE id = ? AND user_id = ?",
                               (contract_id, owner_id))
        else:
            cur = conn.execute("DELETE FROM contracts WHERE id = ?", (contract_id,))
        return cur.rowcount > 0


# ---------------- Auth users/sessions + guest merge ----------------
# Supabase when cl_users/cl_sessions exist; otherwise SQLite fallback so
# auth still works locally / before the migration SQL is run. A missing
# auth table must NOT trip the contracts Supabase cooldown.
def _auth_use_supabase(db_path: Path | str | None = None) -> bool:
    return db_path is None and _sb_config() is not None and _sb_has_auth()

def create_user(user: dict[str, Any], db_path: Path | str | None = None) -> None:
    if _auth_use_supabase(db_path):
        _sb_upsert("cl_users", [user]); return
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO users (id,email,password_hash,created_at) VALUES (?,?,?,?)",
                     (user["id"], user["email"], user["password_hash"], user.get("created_at", "")))

def get_user_by_email(email: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    if _auth_use_supabase(db_path):
        rows = _sb_select("cl_users", {"email": f"eq.{email}"})
        return rows[0] if rows else None
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        return dict(row) if row else None

def get_user_by_id(user_id: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    if _auth_use_supabase(db_path):
        rows = _sb_select("cl_users", {"id": f"eq.{user_id}"})
        return rows[0] if rows else None
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        return dict(row) if row else None

def create_session(session: dict[str, Any], db_path: Path | str | None = None) -> None:
    if _auth_use_supabase(db_path):
        _sb_upsert("cl_sessions", [session]); return
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("INSERT INTO sessions (id,user_id,token_hash,expires_at,created_at) VALUES (?,?,?,?,?)",
                     (session["id"], session["user_id"], session["token_hash"],
                      session["expires_at"], session.get("created_at", "")))

def get_session_by_token_hash(token_hash: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    if _auth_use_supabase(db_path):
        rows = _sb_select("cl_sessions", {"token_hash": f"eq.{token_hash}"})
        return rows[0] if rows else None
    init_db(db_path)
    with get_connection(db_path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE token_hash=?", (token_hash,)).fetchone()
        return dict(row) if row else None

def delete_session_by_token_hash(token_hash: str, db_path: Path | str | None = None) -> None:
    if _auth_use_supabase(db_path):
        _sb_request("DELETE", "cl_sessions", {"token_hash": f"eq.{token_hash}"}); return
    init_db(db_path)
    with get_connection(db_path) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

def merge_guest_workspace(guest_id: str, user_id: str,
                          db_path: Path | str | None = None) -> int:
    """Move a guest workspace (guest:<uuid>) into the new account."""
    guest_owner = guest_id if guest_id.startswith("guest:") else f"guest:{guest_id}"
    if _use_supabase(db_path) and _sb_has_user_id():
        rows = _sb_select("cl_contracts", {"user_id": f"eq.{guest_owner}", "select": "id"})
        for r in rows:
            _sb_patch("cl_contracts", r["id"], {"user_id": user_id})
        return len(rows)
    if db_path is None and _sb_config() is not None:
        return 0  # Supabase contracts, migration not run yet: nothing scoped to move
    init_db(db_path)
    with get_connection(db_path) as conn:
        cur = conn.execute("UPDATE contracts SET user_id=? WHERE user_id=?", (user_id, guest_owner))
        return cur.rowcount

