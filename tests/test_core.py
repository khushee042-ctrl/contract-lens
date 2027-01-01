"""End-to-end verification tests for ContractLens core, ingestion, DB, and HTTP server."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import storage  # noqa: E402
from core.dates_and_scores import (  # noqa: E402
    compute_health_score,
    compute_notice_deadline,
    generate_contract_reminders,
)
from core.doc_processor import ingest_document  # noqa: E402
from core.exporter import export_deadlines_to_ics  # noqa: E402
from core.local_fallback import analyze_contract_heuristic  # noqa: E402
from core.sample_generator import ensure_sample_contracts  # noqa: E402
from server import ContractLensHandler  # noqa: E402


class ContractLensTests(unittest.TestCase):
    def test_dates_and_health_score(self) -> None:
        deadline = compute_notice_deadline("2027-03-01", auto_renewal=True, renewal_notice_days=60)
        self.assertEqual(deadline, "2026-12-31")
        self.assertIsNone(compute_notice_deadline("2027-03-01", auto_renewal=False, renewal_notice_days=60))

        risks = [
            {"kind": "risky_clause", "severity": "high"},
            {"kind": "missing_clause", "severity": "high"},
            {"kind": "risky_clause", "severity": "medium"},
        ]
        # 100 - 20 - (20+5) - 10 = 45
        self.assertEqual(compute_health_score(risks), 45)

    def test_sample_generation_and_pdf_docx_ingestion(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            samples = ensure_sample_contracts(tmp_path / "samples")
            self.assertEqual(len(samples), 4)

            pdf_sample = next(p for p in samples if p.name.startswith("01_CloudPulse"))
            res_pdf = ingest_document(pdf_sample, tmp_path / "norm_pdf.pdf")
            self.assertEqual(res_pdf["page_count"], 4)
            self.assertIn("=== PAGE 1 ===", res_pdf["annotated_text"])
            self.assertIn("=== PAGE 4 ===", res_pdf["annotated_text"])
            self.assertTrue(len(res_pdf["chunks"]) >= 4)

            docx_sample = next(p for p in samples if p.suffix == ".docx")
            res_docx = ingest_document(docx_sample, tmp_path / "norm_docx.pdf")
            self.assertGreaterEqual(res_docx["page_count"], 1)
            self.assertIn("VENDOR SUPPORT", res_docx["annotated_text"])

    def test_sqlite_storage_and_hybrid_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test.db"
            today = date.today()
            exp = (today + timedelta(days=20)).isoformat()
            notice_dl = compute_notice_deadline(exp, True, 10)

            contract = {
                "id": "ctr_test1",
                "title": "CloudPulse SaaS Agreement",
                "filename": "saas.pdf",
                "file_path": "/tmp/saas.pdf",
                "contract_type": "SaaS",
                "parties": [{"name": "NovaRetail Inc.", "role": "Customer", "page": 1}],
                "effective_date": (today - timedelta(days=345)).isoformat(),
                "expiration_date": exp,
                "auto_renewal": True,
                "renewal_notice_days": 10,
                "notice_deadline_date": notice_dl,
                "payment_terms": [{"amount": 48000, "currency": "USD", "frequency": "annual"}],
                "health_score": 50,
                "executive_summary": "Annual SaaS contract with 60-day auto-renewal.",
                "created_at": today.isoformat(),
            }
            chunks = [
                {
                    "id": "chk_1",
                    "page_number": 3,
                    "section_title": "6. Limitation of Liability",
                    "content": "Customer liability for confidentiality breach shall be unlimited.",
                    "embedding": [0.9, 0.1, 0.0],
                },
                {
                    "id": "chk_2",
                    "page_number": 2,
                    "section_title": "3. Renewal",
                    "content": "Agreement renews automatically unless notice is given 10 days prior.",
                    "embedding": [0.1, 0.9, 0.0],
                },
            ]
            risks = [
                {
                    "id": "rsk_1",
                    "kind": "risky_clause",
                    "pillar": "Liability",
                    "severity": "high",
                    "title": "Unlimited Liability",
                    "explanation": "No cap on customer damages.",
                    "suggested_redline": "Cap liability at 12 months fees.",
                    "source_page": 3,
                    "source_quote": "Customer liability... shall be unlimited.",
                    "consensus_verified": True,
                    "consensus_note": "Verified",
                }
            ]
            obligations = [
                {
                    "id": "obl_1",
                    "owner": "Us",
                    "action_title": "Submit quarterly seat report",
                    "due_date": (today + timedelta(days=12)).isoformat(),
                    "due_rule": "Quarterly",
                    "recurrence": "quarterly",
                    "status": "pending",
                    "source_page": 3,
                    "source_quote": "Customer shall submit quarterly active-seat reconciliation",
                }
            ]
            reminders = generate_contract_reminders(
                "ctr_test1", "CloudPulse SaaS Agreement", exp, notice_dl, obligations, reference_date=today
            )
            storage.save_contract_bundle(contract, chunks, risks, obligations, reminders, db_path=db_path)

            detail = storage.get_contract_detail("ctr_test1", db_path=db_path)
            self.assertIsNotNone(detail)
            self.assertEqual(detail["health_score"], 50)
            self.assertEqual(len(detail["obligations"]), 1)

            hits = storage.hybrid_search_chunks("unlimited liability cap", [0.85, 0.15, 0.0], db_path=db_path)
            self.assertEqual(hits[0]["page_number"], 3)

            updated = storage.update_obligation_status("obl_1", "completed", db_path=db_path)
            self.assertEqual(updated["status"], "completed")
            snap = storage.get_portfolio_snapshot(db_path=db_path)
            self.assertEqual(snap["open_obligations_count"], 0)
            self.assertEqual(len(snap["all_obligations"]), 1)

            updated_ctr = storage.update_contract_status("ctr_test1", "Negotiating", db_path=db_path)
            self.assertEqual(updated_ctr["status"], "Negotiating")

            pb = storage.save_playbook({"max_notice_days": 45, "require_dpa": False}, db_path=db_path)
            self.assertEqual(pb["max_notice_days"], 45)
            self.assertFalse(pb["require_dpa"])

            ics_output = export_deadlines_to_ics(db_path=str(db_path))
            self.assertIn("BEGIN:VCALENDAR", ics_output)
            self.assertIn("CloudPulse SaaS Agreement", ics_output)

    def test_heuristic_fallback_and_http_routes(self) -> None:
        storage.init_db()
        samples = ensure_sample_contracts(ROOT / "data" / "samples")
        with tempfile.TemporaryDirectory() as tmp:
            ingested = ingest_document(samples[0], Path(tmp) / "h.pdf")
            res = analyze_contract_heuristic(ingested["annotated_text"], samples[0].name)
            self.assertGreaterEqual(len(res["risks"]), 2)
            self.assertGreaterEqual(len(res["obligations"]), 1)

        server = ThreadingHTTPServer(("127.0.0.1", 0), ContractLensHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for path in ("/api/health", "/api/playbook", "/api/contracts", "/api/export.ics", "/", "/studio", "/login"):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
            for vendor_path in (
                "/vendor/three/three.module.min.js",
                "/vendor/three/OrbitControls.js",
                "/vendor/pdfjs/pdf.min.mjs",
            ):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}{vendor_path}", timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = resp.read(128)
                    self.assertTrue(len(body) > 20)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
