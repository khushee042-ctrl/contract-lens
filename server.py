"""ContractLens HTTP API & static web studio server."""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import socket
import threading
import uuid
from datetime import datetime, timezone
from email.parser import BytesParser
from email.policy import default as email_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from dotenv import load_dotenv

from core import auth, storage
from core.ai_pipeline import ContractAIClient, FLASH_MODEL, GROQ_MODEL, HF_RERANK_MODEL, PRO_MODEL
from core.comparator import compare_contracts_semantic
from core.dates_and_scores import (
    compute_health_score,
    compute_notice_deadline,
    generate_contract_reminders,
)
from core.doc_processor import ingest_document
from core.exporter import export_deadlines_to_ics
from core.local_fallback import analyze_contract_heuristic, answer_question_heuristic
from core.reminders import run_reminder_check, start_reminder_scheduler
from core.sample_generator import ensure_sample_contracts


ROOT_DIR = Path(__file__).resolve().parent
load_dotenv(ROOT_DIR / ".env")

WEB_DIR = ROOT_DIR / "web"
NODE_MODULES_DIR = ROOT_DIR / "node_modules"
DATA_DIR = ROOT_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
SAMPLES_DIR = DATA_DIR / "samples"


RUNTIME_KEYS: dict[str, str] = {
    "gemini_api_key": os.getenv("GEMINI_API_KEY", "").strip(),
    "groq_api_key": os.getenv("GROQ_API_KEY", "").strip(),
    "hf_api_token": os.getenv("HF_API_TOKEN", "").strip(),
}


def get_ai_client() -> ContractAIClient:
    return ContractAIClient(
        gemini_api_key=RUNTIME_KEYS["gemini_api_key"],
        groq_api_key=RUNTIME_KEYS["groq_api_key"],
        hf_api_token=RUNTIME_KEYS["hf_api_token"],
    )


def process_contract_file(source_path: Path, original_filename: str, allow_heuristic: bool = True, owner_id: str = 'demo') -> dict[str, Any]:
    """Ingest PDF/DOCX, run parallel AI pipeline against company playbook, compute scores/dates, and save."""
    ai = get_ai_client()
    playbook = storage.get_playbook()
    contract_id = f"ctr_{uuid.uuid4().hex[:10]}"
    normalized_pdf = UPLOADS_DIR / f"{contract_id}.pdf"
    ingested = ingest_document(source_path, normalized_pdf)

    if ai.has_gemini:
        analysis = ai.analyze_contract_parallel(
            annotated_text=ingested["annotated_text"],
            chunks=ingested["chunks"],
            pdf_path=ingested["pdf_path"],
            low_text_pages=ingested["low_text_pages"],
            playbook=playbook,
        )
    elif allow_heuristic:
        analysis = analyze_contract_heuristic(ingested["annotated_text"], original_filename, playbook=playbook)
    else:
        raise ValueError("Server AI key is not configured in .env.")

    meta = analysis["metadata"]
    risks = analysis["risks"]
    obligations = analysis["obligations"]

    effective_date = meta.get("effective_date")
    expiration_date = meta.get("expiration_date")
    auto_renewal = bool(meta.get("auto_renewal", False))
    notice_days = meta.get("renewal_notice_days")
    notice_deadline = compute_notice_deadline(expiration_date, auto_renewal, notice_days)
    health_score = compute_health_score(risks)

    title = meta.get("title") or Path(original_filename).stem
    reminders = generate_contract_reminders(
        contract_id=contract_id,
        contract_title=title,
        expiration_date=expiration_date,
        notice_deadline_date=notice_deadline,
        obligations=obligations,
    )

    contract_row = {
        "id": contract_id,
        "title": title,
        "filename": original_filename,
        "file_path": ingested["pdf_path"],
        "contract_type": meta.get("contract_type", "Other"),
        "parties": meta.get("parties", []),
        "effective_date": effective_date,
        "expiration_date": expiration_date,
        "auto_renewal": auto_renewal,
        "renewal_notice_days": notice_days,
        "notice_deadline_date": notice_deadline,
        "payment_terms": meta.get("payment_terms", []),
        "health_score": health_score,
        "executive_summary": meta.get("executive_summary", ""),
        "status": "Expiring Soon" if notice_deadline else "In Review",
        "model_trace": analysis["model_trace"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "user_id": owner_id,
    }

    storage.save_contract_bundle(
        contract=contract_row,
        chunks=ingested["chunks"],
        risks=risks,
        obligations=obligations,
        reminders=reminders,
    )
    return storage.get_contract_detail(contract_id, owner_id=owner_id) or contract_row


class ContractLensHandler(BaseHTTPRequestHandler):
    """REST API + static web + vendor module handler."""

    server_version = "ContractLens/1.0"

    def log_message(self, format: str, *args: Any) -> None:
        return  # Keep terminal output clean

    def _actor(self) -> tuple[str | None, dict[str, Any] | None, bool]:
        """(owner_id, user, bad_token). Guest: X-ContractLens-Guest uuid header."""
        header = self.headers.get("Authorization", "")
        if header.startswith("Bearer "):
            user = auth.user_for_token(header[7:].strip())
            if user:
                return user["id"], user, False
            return None, None, True
        guest = (self.headers.get("X-ContractLens-Guest", "") or "").strip()
        if re.fullmatch(r"[A-Za-z0-9-]{8,64}", guest):
            return f"guest:{guest}", None, False
        return None, None, False

    def _owner(self) -> str:
        owner, _user, _bad = self._actor()
        return owner or "__demo_only__"

    def _require_actor(self) -> str | None:
        owner, _user, bad = self._actor()
        if bad:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Session expired. Sign in again."})
            return None
        if not owner:
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Sign in or continue as guest first."})
            return None
        return owner

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self._send_json(HTTPStatus.OK, {"status": "ok", "workspace": "NovaRetail Legal", **storage.database_status()})
            return

        if path == "/api/playbook":
            self._send_json(HTTPStatus.OK, storage.get_playbook())
            return

        if path == "/api/auth/me":
            _owner, user, bad = self._actor()
            if bad:
                self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "Session expired. Sign in again."})
                return
            self._send_json(HTTPStatus.OK, {"user": user, "guest": user is None})
            return

        if path == "/api/contracts":
            owner = self._owner()
            self._send_json(
                HTTPStatus.OK,
                {
                    "contracts": storage.list_contracts(owner_id=owner),
                    "portfolio": storage.get_portfolio_snapshot(owner_id=owner),
                },
            )
            return

        if path == "/api/samples":
            samples = ensure_sample_contracts(SAMPLES_DIR)
            self._send_json(
                HTTPStatus.OK,
                {
                    "samples": [
                        {"filename": p.name, "size_bytes": p.stat().st_size}
                        for p in sorted(samples, key=lambda x: x.name)
                    ]
                },
            )
            return

        if path == "/api/reminders":
            self._send_json(HTTPStatus.OK, {"reminders": storage.list_due_reminders(owner_id=self._owner())})
            return

        if path == "/api/export.ics":
            ics_text = export_deadlines_to_ics(owner_id=self._owner())
            data = ics_text.encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/calendar; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="contractlens-deadlines.ics"')
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return

        m_pdf = re.fullmatch(r"/api/contracts/([^/]+)/pdf", path)
        if m_pdf:
            detail = storage.get_contract_detail(m_pdf.group(1), owner_id=self._owner())
            if not detail or not Path(detail["file_path"]).exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract PDF not found"})
                return
            self._send_file(Path(detail["file_path"]), "application/pdf")
            return

        m_detail = re.fullmatch(r"/api/contracts/([^/]+)", path)
        if m_detail:
            detail = storage.get_contract_detail(m_detail.group(1), owner_id=self._owner())
            if not detail:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract not found"})
                return
            self._send_json(HTTPStatus.OK, detail)
            return

        if path.startswith("/api/"):
            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            if path in ("/api/auth/signup", "/api/auth/login"):
                body = self._read_json_body()
                try:
                    if path.endswith("signup"):
                        guest = (body.get("guest_id") or self.headers.get("X-ContractLens-Guest", "")).strip()
                        result = auth.signup(body.get("email", ""), body.get("password", ""),
                                             guest_id=guest or None)
                        self._send_json(HTTPStatus.CREATED, result)
                    else:
                        result = auth.login(body.get("email", ""), body.get("password", ""),
                                            client_ip=self.client_address[0] if self.client_address else "")
                        self._send_json(HTTPStatus.OK, result)
                except auth.AuthError as exc:
                    self._send_json(HTTPStatus(exc.status), {"error": str(exc)})
                return

            if path == "/api/auth/logout":
                header = self.headers.get("Authorization", "")
                if header.startswith("Bearer "):
                    auth.logout(header[7:].strip())
                self._send_json(HTTPStatus.OK, {"ok": True})
                return

            if path == "/api/contracts/upload":
                owner = self._require_actor()
                if not owner:
                    return
                filename, file_bytes = self._read_multipart_file()
                if not filename:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "No file uploaded."})
                    return
                UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
                temp_path = UPLOADS_DIR / f"tmp_{uuid.uuid4().hex[:8]}_{Path(filename).name}"
                temp_path.write_bytes(file_bytes)
                try:
                    detail = process_contract_file(temp_path, Path(filename).name, owner_id=owner)
                finally:
                    if temp_path.exists():
                        temp_path.unlink()
                self._send_json(HTTPStatus.CREATED, detail)
                return

            if path == "/api/samples/load":
                if not self._require_actor():
                    return
                body = self._read_json_body()
                filename = body.get("filename", "")
                samples = ensure_sample_contracts(SAMPLES_DIR)
                target = next((p for p in samples if p.name == filename), None)
                if not target:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Sample file not found."})
                    return
                existing = next(
                    (c for c in storage.list_contracts(owner_id="__demo_only__")
                     if c.get("filename") == target.name),
                    None,
                )
                if existing:
                    self._send_json(HTTPStatus.OK, storage.get_contract_detail(existing["id"], owner_id="__demo_only__") or existing)
                    return
                detail = process_contract_file(target, target.name, owner_id="demo")
                self._send_json(HTTPStatus.CREATED, detail)
                return

            if path == "/api/chat":
                body = self._read_json_body()
                question = (body.get("question") or "").strip()
                contract_id = body.get("contract_id") or None
                if not question:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Question is required."})
                    return
                ai = get_ai_client()
                q_vecs = ai.embed_texts([question]) if ai.has_gemini else []
                q_emb = q_vecs[0] if q_vecs else None
                owner = self._owner()
                if contract_id and not storage.get_contract_detail(contract_id, owner_id=owner):
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract not found"})
                    return
                candidates = storage.hybrid_search_chunks(question, q_emb, contract_id=contract_id, top_k=12, owner_id=owner)
                snapshot = storage.get_portfolio_snapshot(owner_id=owner)
                if ai.has_gemini:
                    reply = ai.route_and_answer_chat(question, snapshot, candidates, scoped_contract_id=contract_id)
                else:
                    reply = answer_question_heuristic(question, snapshot, candidates)
                self._send_json(HTTPStatus.OK, reply)
                return

            if path == "/api/compare":
                body = self._read_json_body()
                id_a = body.get("contract_a_id")
                id_b = body.get("contract_b_id")
                if not id_a or not id_b or id_a == id_b:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Select two different contracts to compare."})
                    return
                owner = self._owner()
                ca = storage.get_contract_detail(id_a, owner_id=owner)
                cb = storage.get_contract_detail(id_b, owner_id=owner)
                if not ca or not cb:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "One or both contracts not found."})
                    return
                chunks_a = storage.get_contract_chunks_with_embeddings(id_a, owner_id=owner)
                chunks_b = storage.get_contract_chunks_with_embeddings(id_b, owner_id=owner)
                result = compare_contracts_semantic(ca, chunks_a, cb, chunks_b, get_ai_client())
                self._send_json(HTTPStatus.OK, result)
                return

            m_redline = re.fullmatch(r"/api/risks/([^/]+)/redline-email", path)
            if m_redline:
                risk = storage.get_risk_by_id(m_redline.group(1), owner_id=self._owner())
                if not risk:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Risk item not found."})
                    return
                ai = get_ai_client()
                if ai.has_gemini:
                    email_draft = ai.draft_redline_email(risk)
                else:
                    email_draft = {
                        "subject": f"Proposed Revision: {risk['title']} ({risk.get('contract_title', 'Agreement')})",
                        "body": (
                            f"Hi Team,\n\nDuring our review of {risk.get('contract_title', 'the agreement')}"
                            + (f" (Page {risk['source_page']})" if risk.get("source_page") else "")
                            + f", we noticed an item regarding '{risk['title']}'.\n\n"
                            f"Concern: {risk['explanation']}\n\n"
                            f"Could we update this language to:\n\"{risk['suggested_redline']}\"\n\n"
                            "Best regards,\nLegal & Procurement Team"
                        ),
                    }
                self._send_json(HTTPStatus.OK, email_draft)
                return

            if path == "/api/reminders/run-check":
                owner = self._require_actor()
                if not owner:
                    return
                res = run_reminder_check(owner_id=owner)
                self._send_json(HTTPStatus.OK, res)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown endpoint: {path}"})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/api/playbook":
            _owner, user, bad = self._actor()
            if bad or not user:
                self._send_json(HTTPStatus.UNAUTHORIZED,
                                {"error": "Sign in to change the shared playbook."})
                return
            body = self._read_json_body()
            saved = storage.save_playbook(body)
            self._send_json(HTTPStatus.OK, saved)
            return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown PUT endpoint"})

    def do_PATCH(self) -> None:
        parsed = urlparse(self.path)
        m_ctr = re.fullmatch(r"/api/contracts/([^/]+)", parsed.path)
        if m_ctr:
            body = self._read_json_body()
            status = body.get("status", "In Review")
            if status not in ("In Review", "Negotiating", "Active", "Expiring Soon", "Archived"):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid contract status"})
                return
            owner = self._require_actor()
            if not owner:
                return
            detail = storage.get_contract_detail(m_ctr.group(1), owner_id=owner)
            if not detail:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract not found"})
                return
            if detail.get("is_demo"):
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Demo contracts are read-only."})
                return
            updated = storage.update_contract_status(m_ctr.group(1), status, owner_id=owner)
            if not updated:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract not found"})
                return
            self._send_json(HTTPStatus.OK, updated)
            return

        m_ob = re.fullmatch(r"/api/obligations/([^/]+)", parsed.path)
        if not m_ob:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown PATCH endpoint"})
            return
        body = self._read_json_body()
        status = body.get("status", "pending")
        if status not in ("pending", "completed", "overdue"):
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid status"})
            return
        owner = self._require_actor()
        if not owner:
            return
        updated = storage.update_obligation_status(m_ob.group(1), status, owner_id=owner)
        if not updated:
            self._send_json(HTTPStatus.FORBIDDEN,
                            {"error": "Obligation not found or demo contracts are read-only."})
            return
        self._send_json(HTTPStatus.OK, updated)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        m_del = re.fullmatch(r"/api/contracts/([^/]+)", parsed.path)
        if not m_del:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Unknown DELETE endpoint"})
            return
        cid = m_del.group(1)
        owner = self._require_actor()
        if not owner:
            return
        detail = storage.get_contract_detail(cid, owner_id=owner)
        if not detail:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Contract not found"})
            return
        if detail.get("is_demo"):
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "Demo contracts are read-only."})
            return
        storage.delete_contract(cid, owner_id=owner)
        pdf_path = Path(detail["file_path"])
        if pdf_path.exists() and UPLOADS_DIR in pdf_path.parents:
            pdf_path.unlink(missing_ok=True)
        self._send_json(HTTPStatus.OK, {"deleted": cid})

    def _serve_static(self, req_path: str) -> None:
        # Vendored copies under web/vendor/ ship with the repo so hosts
        # without node_modules (e.g. Render Python) still serve 3D/PDF.
        if req_path.startswith("/vendor/"):
            rel = req_path.removeprefix("/vendor/")
            vendor_root = (WEB_DIR / "vendor").resolve()
            target = (vendor_root / rel).resolve()
            if str(target).startswith(str(vendor_root)) and target.is_file():
                self._send_file(target, "application/javascript; charset=utf-8")
                return
        if req_path == "/vendor/three/OrbitControls.js":
            target = (NODE_MODULES_DIR / "three" / "examples" / "jsm" / "controls" / "OrbitControls.js").resolve()
            if not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._send_file(target, "application/javascript; charset=utf-8")
            return

        if req_path.startswith("/vendor/three/"):
            rel = req_path.removeprefix("/vendor/three/")
            target = (NODE_MODULES_DIR / "three" / "build" / rel).resolve()
            if not str(target).startswith(str((NODE_MODULES_DIR / "three" / "build").resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._send_file(target, "application/javascript; charset=utf-8")
            return

        if req_path.startswith("/vendor/pdfjs/"):
            rel = req_path.removeprefix("/vendor/pdfjs/")
            target = (NODE_MODULES_DIR / "pdfjs-dist" / "build" / rel).resolve()
            if not str(target).startswith(str((NODE_MODULES_DIR / "pdfjs-dist" / "build").resolve())) or not target.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            self._send_file(target, "application/javascript; charset=utf-8")
            return

        if req_path in ("/", ""):
            clean = "landing.html" if (WEB_DIR / "landing.html").is_file() else "index.html"
        elif req_path in ("/studio", "/studio/"):
            clean = "index.html"
        elif req_path in ("/login", "/login/"):
            clean = "login.html"
        else:
            clean = req_path.lstrip("/")
        target = (WEB_DIR / clean).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            target = WEB_DIR / "index.html"
        if not target.is_file():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix in (".js", ".mjs"):
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            mime = "text/html; charset=utf-8"
        self._send_file(target, mime or "application/octet-stream")

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _read_multipart_file(self) -> tuple[str | None, bytes]:
        content_type = self.headers.get("Content-Type", "")
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length)
        raw_msg = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body
        msg = BytesParser(policy=email_policy).parsebytes(raw_msg)
        for part in msg.iter_parts():
            filename = part.get_filename()
            if filename:
                return filename, part.get_payload(decode=True) or b""
        return None, b""

    def _send_json(self, status: HTTPStatus, payload: Any) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path: Path, content_type: str) -> None:
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _get_lan_ip() -> str:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        return ip
    except Exception:
        return "127.0.0.1"


def seed_demo_portfolio_if_empty() -> None:
    """Ensure the workspace opens with 3 live contracts ready to inspect immediately."""
    if storage.list_contracts(owner_id="__demo_only__"):
        return
    samples = ensure_sample_contracts(SAMPLES_DIR)
    for p in sorted(samples, key=lambda x: x.name)[:3]:
        try:
            process_contract_file(p, p.name, allow_heuristic=True, owner_id='demo')
        except Exception as exc:
            print(f"[seed fallback] {p.name}: {exc}")
            try:
                # Fall back to local policy engine only if live API is rate-limited during startup seeding
                orig = RUNTIME_KEYS["gemini_api_key"]
                RUNTIME_KEYS["gemini_api_key"] = ""
                process_contract_file(p, p.name, allow_heuristic=True, owner_id='demo')
                RUNTIME_KEYS["gemini_api_key"] = orig
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Run ContractLens server")
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8080")))
    parser.add_argument("--host", default="0.0.0.0")
    args = parser.parse_args()

    storage.init_db()
    ensure_sample_contracts(SAMPLES_DIR)
    seed_demo_portfolio_if_empty()

    stop_event = threading.Event()
    start_reminder_scheduler(stop_event)

    server = ThreadingHTTPServer((args.host, args.port), ContractLensHandler)
    lan_ip = _get_lan_ip()
    print(f"ContractLens 3D Legal Studio running:")
    print(f"  Local:   http://127.0.0.1:{args.port}")
    if args.host == "0.0.0.0":
        print(f"  Network: http://{lan_ip}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        server.server_close()


if __name__ == "__main__":
    main()
