"""Multi-model AI pipeline: Gemini 2.5 Flash/Pro (REST/SDK) + Groq Llama-3.3 + HF Reranker."""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any


FLASH_MODEL = "gemini-3.5-flash-lite"
PRO_MODEL = "gemini-3-flash-preview"
FALLBACK_GEMINI_MODELS = ("gemini-3.5-flash-lite", "gemini-flash-latest", "gemini-3.1-flash-lite-preview")
EMBEDDING_MODELS = ("gemini-embedding-001", "text-embedding-004")
GROQ_MODEL = "llama-3.3-70b-versatile"
HF_RERANK_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"
GEMINI_REST_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


class ContractAIClient:
    """Orchestrates Gemini (REST), Groq (3rd-party verifier), and HuggingFace reranker."""

    def __init__(
        self,
        gemini_api_key: str | None = None,
        groq_api_key: str | None = None,
        hf_api_token: str | None = None,
    ) -> None:
        self.gemini_api_key = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        self.groq_api_key = (groq_api_key or os.getenv("GROQ_API_KEY") or "").strip()
        self.hf_api_token = (hf_api_token or os.getenv("HF_API_TOKEN") or "").strip()

    @property
    def has_gemini(self) -> bool:
        return bool(self.gemini_api_key)

    @property
    def has_groq(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def has_hf(self) -> bool:
        return bool(self.hf_api_token)

    def analyze_contract_parallel(
        self,
        annotated_text: str,
        chunks: list[dict[str, Any]],
        pdf_path: str | None = None,
        low_text_pages: list[int] | None = None,
        playbook: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Run OCR fallback (if scanned), parallel Gemini Flash/Pro extraction, Groq consensus, and embeddings."""
        if not self.has_gemini:
            raise RuntimeError("GEMINI_API_KEY is not configured in server .env.")

        working_text = annotated_text
        used_multimodal_ocr = False
        if pdf_path and low_text_pages and len(working_text.strip()) < 300:
            working_text = self._ocr_pdf_with_gemini(pdf_path)
            used_multimodal_ocr = True

        with ThreadPoolExecutor(max_workers=4) as pool:
            f_extract = pool.submit(self._extract_core_metadata, working_text)
            f_risks = pool.submit(self._audit_risks_and_gaps, working_text, playbook)
            f_obligations = pool.submit(self._extract_obligations, working_text)
            f_embeddings = pool.submit(self.embed_texts, [c["content"] for c in chunks])

            metadata = f_extract.result()
            risks = f_risks.result()
            obligations = f_obligations.result()
            embeddings = f_embeddings.result()

        for chunk, emb in zip(chunks, embeddings):
            chunk["embedding"] = emb

        groq_used = False
        if self.has_groq and risks:
            risks = self._verify_risks_with_groq(risks)
            groq_used = True

        return {
            "metadata": metadata,
            "risks": risks,
            "obligations": obligations,
            "ocr_used": used_multimodal_ocr,
            "ocr_text": working_text if used_multimodal_ocr else None,
            "model_trace": {
                "extractor": FLASH_MODEL,
                "risk_auditor": PRO_MODEL,
                "embeddings": EMBEDDING_MODELS[0],
                "consensus_verifier": GROQ_MODEL if groq_used else "not_configured",
                "reranker": HF_RERANK_MODEL if self.has_hf else "hybrid_bm25_vector",
            },
        }

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Generate vector embeddings via Gemini batchEmbedContents REST API."""
        if not texts or not self.has_gemini:
            return [[] for _ in texts]

        for model_name in EMBEDDING_MODELS:
            try:
                vectors: list[list[float]] = []
                for i in range(0, len(texts), 25):
                    batch = texts[i : i + 25]
                    payload = {
                        "requests": [
                            {
                                "model": f"models/{model_name}",
                                "content": {"parts": [{"text": t[:8000]}]},
                            }
                            for t in batch
                        ]
                    }
                    res = self._gemini_post(f"{model_name}:batchEmbedContents", payload, timeout=30)
                    for item in res.get("embeddings", []):
                        vectors.append(list(item.get("values", [])))
                if len(vectors) == len(texts):
                    return vectors
            except Exception:
                continue
        return [[] for _ in texts]

    def rerank_chunks_hf(
        self, question: str, candidates: list[dict[str, Any]], top_n: int = 5
    ) -> tuple[list[dict[str, Any]], str]:
        """Use 3rd-party HuggingFace Cross-Encoder if token is present, else return top hybrid scores."""
        if not self.has_hf or len(candidates) <= 1:
            return candidates[:top_n], "hybrid_bm25_vector"

        payload = {
            "inputs": [{"text": question, "text_pair": c["content"][:1200]} for c in candidates[:10]]
        }
        req = urllib.request.Request(
            f"https://api-inference.huggingface.co/models/{HF_RERANK_MODEL}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.hf_api_token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                scores = json.loads(resp.read().decode("utf-8"))
            if isinstance(scores, list) and len(scores) == len(candidates[:10]):
                rescored = []
                for cand, sc in zip(candidates[:10], scores):
                    val = sc.get("score", 0.0) if isinstance(sc, dict) else float(sc)
                    copy_c = dict(cand)
                    copy_c["rerank_score"] = round(float(val), 4)
                    rescored.append(copy_c)
                rescored.sort(key=lambda x: x["rerank_score"], reverse=True)
                return rescored[:top_n], HF_RERANK_MODEL
        except Exception:
            pass
        return candidates[:top_n], "hybrid_bm25_vector"

    def route_and_answer_chat(
        self,
        question: str,
        portfolio_snapshot: dict[str, Any],
        retrieved_chunks: list[dict[str, Any]],
        scoped_contract_id: str | None = None,
    ) -> dict[str, Any]:
        """Route between Portfolio SQL Analytics and Grounded Page-Cited Clause RAG."""
        if not self.has_gemini:
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        route = self._classify_chat_route(question, scoped_contract_id)
        if route == "PORTFOLIO_SQL":
            prompt = (
                "You are ContractLens Portfolio Analyst. Today's date is "
                f"{date.today().isoformat()}.\n"
                "Answer the user's portfolio question using ONLY the verified database snapshot JSON below.\n"
                "Be crisp, cite exact contract titles, dates, and dollar amounts, and list items clearly.\n\n"
                f"DATABASE SNAPSHOT:\n{json.dumps(portfolio_snapshot, indent=2)}\n\n"
                f"USER QUESTION: {question}"
            )
            answer_text, model_used = self._generate_text_with_fallback(prompt, FLASH_MODEL)
            return {
                "route": "PORTFOLIO_SQL",
                "answer": answer_text,
                "citations": [],
                "model_used": model_used,
            }

        reranked, reranker_used = self.rerank_chunks_hf(question, retrieved_chunks, top_n=5)
        excerpts = "\n\n".join(
            f"[EXCERPT {i+1} | Contract: {c['contract_title']} | Page {c['page_number']} | Section: {c['section_title']}]\n{c['content']}"
            for i, c in enumerate(reranked)
        )
        schema = {
            "type": "OBJECT",
            "properties": {
                "answer": {"type": "STRING"},
                "citations": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "contract_title": {"type": "STRING"},
                            "page": {"type": "INTEGER"},
                            "quote": {"type": "STRING"},
                        },
                        "required": ["contract_title", "page", "quote"],
                    },
                },
            },
            "required": ["answer", "citations"],
        }
        prompt = (
            "You are ContractLens Grounded Legal Assistant. Answer the user's question using ONLY the excerpts below.\n"
            "Rules:\n"
            "1. Cite [Page X] inline next to every factual claim.\n"
            "2. Include each cited source in the `citations` array with the exact page number and verbatim short quote.\n"
            "3. If the answer is not in the excerpts, state clearly: 'Not specified in the analyzed contract sections.'\n\n"
            f"EXCERPTS:\n{excerpts}\n\n"
            f"USER QUESTION: {question}"
        )
        try:
            res = self._call_gemini_json(FLASH_MODEL, prompt, schema)
            citations = res.get("citations", [])
            title_to_id = {c["contract_title"]: c["contract_id"] for c in reranked}
            for cit in citations:
                cit["contract_id"] = title_to_id.get(
                    cit.get("contract_title"),
                    scoped_contract_id or (reranked[0]["contract_id"] if reranked else None),
                )
            return {
                "route": f"CLAUSE_RAG ({reranker_used})",
                "answer": res.get("answer", ""),
                "citations": citations,
                "model_used": FLASH_MODEL,
            }
        except Exception:
            answer_text, model_used = self._generate_text_with_fallback(prompt, FLASH_MODEL)
            return {
                "route": f"CLAUSE_RAG ({reranker_used})",
                "answer": answer_text,
                "citations": [
                    {
                        "contract_id": c["contract_id"],
                        "contract_title": c["contract_title"],
                        "page": c["page_number"],
                        "quote": c["content"][:160],
                    }
                    for c in reranked[:2]
                ],
                "model_used": model_used,
            }

    def draft_redline_email(self, risk: dict[str, Any]) -> dict[str, str]:
        """Generate a polite vendor negotiation email + replacement clause text."""
        if not self.has_gemini:
            raise RuntimeError("GEMINI_API_KEY is not configured.")

        parties = ", ".join(p.get("name", "") for p in risk.get("parties", []) if p.get("name"))
        prompt = (
            "Draft a concise, polite, business-ready negotiation email asking the counterparty to revise a contract risk.\n"
            f"Contract: {risk.get('contract_title', 'Agreement')}\n"
            f"Parties: {parties or 'Counterparty'}\n"
            f"Issue Type: {risk.get('kind')}\n"
            f"Risk Title: {risk.get('title')}\n"
            f"Page Reference: {risk.get('source_page') or 'Missing clause'}\n"
            f"Original Clause: {risk.get('source_quote') or 'Not present in draft'}\n"
            f"Business Concern: {risk.get('explanation')}\n"
            f"Proposed Replacement Language: {risk.get('suggested_redline')}\n\n"
            "Return JSON with `subject` and `body`."
        )
        schema = {
            "type": "OBJECT",
            "properties": {
                "subject": {"type": "STRING"},
                "body": {"type": "STRING"},
            },
            "required": ["subject", "body"],
        }
        try:
            return self._call_gemini_json(PRO_MODEL, prompt, schema)
        except Exception:
            return self._call_gemini_json(FLASH_MODEL, prompt, schema)

    def _extract_core_metadata(self, annotated_text: str) -> dict[str, Any]:
        schema = {
            "type": "OBJECT",
            "properties": {
                "title": {"type": "STRING"},
                "contract_type": {
                    "type": "STRING",
                    "enum": ["SaaS", "NDA", "Vendor", "Employment", "Lease", "Other"],
                },
                "parties": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "name": {"type": "STRING"},
                            "role": {"type": "STRING"},
                            "page": {"type": "INTEGER"},
                        },
                        "required": ["name", "role", "page"],
                    },
                },
                "effective_date": {"type": "STRING", "nullable": True},
                "expiration_date": {"type": "STRING", "nullable": True},
                "auto_renewal": {"type": "BOOLEAN"},
                "renewal_notice_days": {"type": "INTEGER", "nullable": True},
                "payment_terms": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "amount": {"type": "NUMBER", "nullable": True},
                            "currency": {"type": "STRING"},
                            "frequency": {"type": "STRING"},
                            "due_rule": {"type": "STRING"},
                            "late_fee": {"type": "STRING", "nullable": True},
                            "source_page": {"type": "INTEGER"},
                            "source_quote": {"type": "STRING"},
                        },
                        "required": ["currency", "frequency", "due_rule", "source_page", "source_quote"],
                    },
                },
                "executive_summary": {"type": "STRING"},
            },
            "required": [
                "title",
                "contract_type",
                "parties",
                "auto_renewal",
                "payment_terms",
                "executive_summary",
            ],
        }
        prompt = (
            "Extract structured business contract intelligence from this page-numbered document.\n"
            "Rules:\n"
            "- Dates MUST be ISO YYYY-MM-DD if stated, otherwise null.\n"
            "- If the contract mentions an initial term (e.g. '12 months from Effective Date') and an effective date, compute expiration_date in YYYY-MM-DD.\n"
            "- `executive_summary` must be 4 crisp plain-English sentences covering scope, duration/renewal, fees, and biggest watchout.\n"
            "- Every payment term must include the exact `source_page` from `=== PAGE X ===` and short verbatim `source_quote`.\n\n"
            f"DOCUMENT:\n{annotated_text[:120000]}"
        )
        return self._call_gemini_json(FLASH_MODEL, prompt, schema)

    def _audit_risks_and_gaps(self, annotated_text: str, playbook: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        pb = playbook or {}
        max_notice = pb.get("max_notice_days", 30)
        max_uplift = pb.get("max_renewal_uplift_pct", 5)
        req_cap = "REQUIRED" if pb.get("require_liability_cap", True) else "optional"
        req_dpa = "REQUIRED" if pb.get("require_dpa", True) else "optional"
        req_term = "REQUIRED" if pb.get("require_termination_convenience", True) else "optional"
        schema = {
            "type": "OBJECT",
            "properties": {
                "items": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "kind": {"type": "STRING", "enum": ["risky_clause", "missing_clause"]},
                            "pillar": {
                                "type": "STRING",
                                "enum": ["Liability", "Renewal", "Termination", "Payment", "Privacy", "IP", "General"],
                            },
                            "severity": {"type": "STRING", "enum": ["high", "medium", "low"]},
                            "title": {"type": "STRING"},
                            "explanation": {"type": "STRING"},
                            "suggested_redline": {"type": "STRING"},
                            "source_page": {"type": "INTEGER", "nullable": True},
                            "source_quote": {"type": "STRING", "nullable": True},
                        },
                        "required": [
                            "kind",
                            "pillar",
                            "severity",
                            "title",
                            "explanation",
                            "suggested_redline",
                        ],
                    },
                }
            },
            "required": ["items"],
        }
        prompt = (
            "You are a senior corporate legal risk auditor protecting the Buyer/Customer (or Receiving Party).\n"
            "Audit this contract against the company's active Legal Playbook:\n"
            f"1. Liability Cap ({req_cap}): Flag uncapped/unlimited liability or extremely low vendor liability.\n"
            f"2. Auto-Renewal Trap: Flag auto-renewal with >{max_notice} days cancellation notice or silent renewals.\n"
            f"3. Termination Rights ({req_term}): Flag inability to terminate for convenience or heavy early-exit penalties.\n"
            f"4. Price Increases: Flag renewal fee increases exceeding {max_uplift}% or uncapped.\n"
            "5. Indemnification: Flag one-sided indemnity obligations.\n"
            f"6. Data Privacy & Security / SLA ({req_dpa}): Check if essential protections are MISSING.\n\n"
            "Rules:\n"
            "- Output BOTH `risky_clause` (clauses present in text, with exact `source_page` and verbatim `source_quote`) AND `missing_clause` (protections absent from the entire contract, with `source_page: null` and `source_quote: null`).\n"
            "- Keep `explanation` jargon-free and concrete (explain financial/operational impact).\n"
            "- Provide actionable `suggested_redline` clause language for every item.\n\n"
            f"DOCUMENT:\n{annotated_text[:120000]}"
        )
        try:
            res = self._call_gemini_json(PRO_MODEL, prompt, schema)
        except Exception:
            res = self._call_gemini_json(FLASH_MODEL, prompt, schema)

        items = res.get("items", [])
        for item in items:
            item["id"] = f"rsk_{uuid.uuid4().hex[:10]}"
            item["consensus_verified"] = False
            item["consensus_note"] = ""
        return items

    def _extract_obligations(self, annotated_text: str) -> list[dict[str, Any]]:
        schema = {
            "type": "OBJECT",
            "properties": {
                "obligations": {
                    "type": "ARRAY",
                    "items": {
                        "type": "OBJECT",
                        "properties": {
                            "owner": {"type": "STRING", "enum": ["Us", "Counterparty"]},
                            "action_title": {"type": "STRING"},
                            "due_date": {"type": "STRING", "nullable": True},
                            "due_rule": {"type": "STRING"},
                            "recurrence": {"type": "STRING", "enum": ["once", "monthly", "quarterly", "annual"]},
                            "source_page": {"type": "INTEGER"},
                            "source_quote": {"type": "STRING"},
                        },
                        "required": [
                            "owner",
                            "action_title",
                            "due_rule",
                            "recurrence",
                            "source_page",
                            "source_quote",
                        ],
                    },
                }
            },
            "required": ["obligations"],
        }
        prompt = (
            "Extract all concrete contractual obligations, deliverables, notices, and payment/reporting duties.\n"
            "Rules:\n"
            "- `owner`: 'Us' if the Customer/Buyer/Client must perform it, 'Counterparty' if the Vendor/Provider/Discloser must perform it.\n"
            "- `due_date`: YYYY-MM-DD if an explicit or clearly derivable date exists, else null.\n"
            "- `due_rule`: concise timing rule (e.g. 'Within 30 days of invoice', 'Quarterly within 10 business days').\n"
            "- Cite exact `source_page` and short verbatim `source_quote`.\n\n"
            f"DOCUMENT:\n{annotated_text[:120000]}"
        )
        res = self._call_gemini_json(FLASH_MODEL, prompt, schema)
        obs = res.get("obligations", [])
        for ob in obs:
            ob["id"] = f"obl_{uuid.uuid4().hex[:10]}"
            ob["status"] = "pending"
        return obs

    def _verify_risks_with_groq(self, risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Call 3rd-party Groq Llama-3.3-70B to independently verify high/medium risk findings."""
        top_risks = [
            {
                "id": r["id"],
                "kind": r["kind"],
                "severity": r["severity"],
                "title": r["title"],
                "quote": r.get("source_quote") or "Missing clause",
                "explanation": r["explanation"],
            }
            for r in risks[:8]
        ]
        prompt = (
            "You are an independent legal risk reviewer. Review these flagged contract risks and confirm whether each is a genuine business risk.\n"
            'Return ONLY valid JSON: {"verdicts": [{"id": "...", "agree": true, "note": "10-word confirmation"}]}\n\n'
            f"RISKS:\n{json.dumps(top_risks)}"
        )
        try:
            raw = self._call_groq_chat(prompt, json_mode=True)
            parsed = json.loads(raw)
            verdict_map = {v["id"]: v for v in parsed.get("verdicts", []) if isinstance(v, dict)}
            for r in risks:
                v = verdict_map.get(r["id"])
                if v:
                    r["consensus_verified"] = bool(v.get("agree", False))
                    r["consensus_note"] = f"Groq Llama-3.3: {v.get('note', 'Verified')}"
        except Exception:
            pass
        return risks

    def _classify_chat_route(self, question: str, scoped_contract_id: str | None) -> str:
        q = question.lower()
        portfolio_signals = (
            "how many contracts",
            "which contracts",
            "all contracts",
            "portfolio",
            "total spend",
            "expiring",
            "renew next",
            "renewing",
            "average health",
            "overdue",
            "upcoming obligations",
        )
        if not scoped_contract_id and any(sig in q for sig in portfolio_signals):
            return "PORTFOLIO_SQL"
        if any(sig in q for sig in ("across all", "in my portfolio", "how many contracts")):
            return "PORTFOLIO_SQL"
        return "CLAUSE_RAG"

    def _ocr_pdf_with_gemini(self, pdf_path: str) -> str:
        b64 = base64.b64encode(open(pdf_path, "rb").read()).decode("ascii")
        payload = {
            "contents": [
                {
                    "parts": [
                        {"inline_data": {"mime_type": "application/pdf", "data": b64}},
                        {"text": "Transcribe this entire PDF page by page. Prefix every page with `=== PAGE X ===`."},
                    ]
                }
            ]
        }
        res = self._gemini_post(f"{FLASH_MODEL}:generateContent", payload, timeout=60)
        return self._extract_text_from_gemini_response(res)

    def _call_gemini_json(self, model: str, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseSchema": schema,
                "temperature": 0.1,
            },
        }
        tried = [model] + [m for m in FALLBACK_GEMINI_MODELS if m != model]
        last_err: Exception | None = None
        for candidate in tried:
            try:
                res = self._gemini_post(f"{candidate}:generateContent", payload, timeout=60)
                text = self._extract_text_from_gemini_response(res)
                return json.loads(text or "{}")
            except Exception as exc:
                last_err = exc
        raise last_err or RuntimeError("All Gemini models failed.")

    def _generate_text_with_fallback(self, prompt: str, model: str) -> tuple[str, str]:
        try:
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.2},
            }
            res = self._gemini_post(f"{model}:generateContent", payload, timeout=45)
            return self._extract_text_from_gemini_response(res), model
        except Exception:
            if self.has_groq:
                return self._call_groq_chat(prompt, json_mode=False), GROQ_MODEL
            raise

    def _gemini_post(self, path: str, payload: dict[str, Any], timeout: int = 45) -> dict[str, Any]:
        url = f"{GEMINI_REST_BASE}/{path}?key={self.gemini_api_key}"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Gemini API error ({exc.code}): {err_body[:300]}") from exc

    @staticmethod
    def _extract_text_from_gemini_response(res: dict[str, Any]) -> str:
        candidates = res.get("candidates") or []
        if not candidates:
            return ""
        parts = (candidates[0].get("content") or {}).get("parts") or []
        return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()

    def _call_groq_chat(self, prompt: str, json_mode: bool = False) -> str:
        body: dict[str, Any] = {
            "model": GROQ_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.1,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.groq_api_key}",
                "Content-Type": "application/json",
                "User-Agent": "ContractLens/1.0",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["choices"][0]["message"]["content"].strip()
