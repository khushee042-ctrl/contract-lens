"""Semantic contract version comparison using embedding alignment + Gemini Pro."""

from __future__ import annotations

import json
import math
from typing import Any

from core.ai_pipeline import FLASH_MODEL, PRO_MODEL, ContractAIClient


def compare_contracts_semantic(
    contract_a: dict[str, Any],
    chunks_a: list[dict[str, Any]],
    contract_b: dict[str, Any],
    chunks_b: list[dict[str, Any]],
    ai_client: ContractAIClient,
) -> dict[str, Any]:
    """Align clauses across versions by meaning and detect material business changes."""
    aligned_pairs = _align_chunks(chunks_a, chunks_b)
    if not ai_client.has_gemini:
        return _compare_heuristic(contract_a, contract_b, aligned_pairs)

    text_a = "\n\n".join(
        f"[v1 | Page {c['page_number']} | {c['section_title']}]\n{c['content']}" for c in chunks_a
    )
    text_b = "\n\n".join(
        f"[v2 | Page {c['page_number']} | {c['section_title']}]\n{c['content']}" for c in chunks_b
    )
    alignment_hints = "\n".join(
        f"- v1 Page {p['a']['page_number']} ({p['a']['section_title']}) <-> v2 Page {p['b']['page_number']} ({p['b']['section_title']}) [sim={p['similarity']}]"
        for p in aligned_pairs[:12]
    )

    schema = {
        "type": "OBJECT",
        "properties": {
            "net_risk_change": {
                "type": "STRING",
                "enum": ["Risk Decreased", "Risk Increased", "Mixed / Neutral"],
            },
            "executive_summary": {"type": "STRING"},
            "changes": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "topic": {"type": "STRING"},
                        "change_type": {"type": "STRING", "enum": ["modified", "added", "removed"]},
                        "business_impact": {"type": "STRING", "enum": ["favorable", "unfavorable", "neutral"]},
                        "severity": {"type": "STRING", "enum": ["high", "medium", "low"]},
                        "summary": {"type": "STRING"},
                        "v1_page": {"type": "INTEGER", "nullable": True},
                        "v1_quote": {"type": "STRING", "nullable": True},
                        "v2_page": {"type": "INTEGER", "nullable": True},
                        "v2_quote": {"type": "STRING", "nullable": True},
                    },
                    "required": [
                        "topic",
                        "change_type",
                        "business_impact",
                        "severity",
                        "summary",
                    ],
                },
            },
        },
        "required": ["net_risk_change", "executive_summary", "changes"],
    }

    prompt = (
        "Compare Contract Version 1 (Baseline) vs Contract Version 2 (Revised) from the Buyer/Customer's perspective.\n"
        "Ignore minor whitespace or renumbering; focus ONLY on substantive legal, financial, or operational differences.\n"
        "Even if a clause moved to a different section/page, match it by topic.\n"
        "Evaluate whether each difference is `favorable`, `unfavorable`, or `neutral` for the Buyer.\n\n"
        f"BASELINE (v1 - {contract_a['title']}):\n{text_a[:55000]}\n\n"
        f"REVISED (v2 - {contract_b['title']}):\n{text_b[:55000]}\n\n"
        f"EMBEDDING CLAUSE ALIGNMENT HINTS:\n{alignment_hints}"
    )

    try:
        result = ai_client._call_gemini_json(PRO_MODEL, prompt, schema)
        result["model_used"] = PRO_MODEL
    except Exception:
        result = ai_client._call_gemini_json(FLASH_MODEL, prompt, schema)
        result["model_used"] = FLASH_MODEL

    result["contract_a"] = {"id": contract_a["id"], "title": contract_a["title"], "health_score": contract_a["health_score"]}
    result["contract_b"] = {"id": contract_b["id"], "title": contract_b["title"], "health_score": contract_b["health_score"]}
    return result


def _align_chunks(chunks_a: list[dict[str, Any]], chunks_b: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pairs = []
    for ca in chunks_a:
        emb_a = ca.get("embedding") or []
        best_b = None
        best_sim = -1.0
        for cb in chunks_b:
            emb_b = cb.get("embedding") or []
            sim = _cosine(emb_a, emb_b) if emb_a and emb_b else _jaccard(ca["content"], cb["content"])
            if sim > best_sim:
                best_sim = sim
                best_b = cb
        if best_b is not None:
            pairs.append({"a": ca, "b": best_b, "similarity": round(best_sim, 3)})
    return pairs


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def _jaccard(a: str, b: str) -> float:
    sa = set(a.lower().split())
    sb = set(b.lower().split())
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _compare_heuristic(
    contract_a: dict[str, Any],
    contract_b: dict[str, Any],
    aligned_pairs: list[dict[str, Any]],
) -> dict[str, Any]:
    changes = []
    for p in aligned_pairs:
        a = p["a"]
        b = p["b"]
        if a["content"].strip() == b["content"].strip():
            continue
        diff_words = abs(len(b["content"]) - len(a["content"]))
        if p["similarity"] < 0.92 or diff_words > 40:
            impact = "favorable" if "mutual" in b["content"].lower() or "capped" in b["content"].lower() else (
                "unfavorable" if "arbitration" in b["content"].lower() or "penalty" in b["content"].lower() else "neutral"
            )
            changes.append(
                {
                    "topic": a["section_title"][:60],
                    "change_type": "modified",
                    "business_impact": impact,
                    "severity": "high" if impact != "neutral" else "low",
                    "summary": f"Clause shifted from v1 Page {a['page_number']} to v2 Page {b['page_number']} (similarity {p['similarity']}).",
                    "v1_page": a["page_number"],
                    "v1_quote": a["content"][:180],
                    "v2_page": b["page_number"],
                    "v2_quote": b["content"][:180],
                }
            )
    net = "Risk Decreased" if contract_b["health_score"] > contract_a["health_score"] else "Mixed / Neutral"
    return {
        "net_risk_change": net,
        "executive_summary": f"Clause comparison complete: {contract_a['title']} (Health {contract_a['health_score']}) vs {contract_b['title']} (Health {contract_b['health_score']}).",
        "changes": changes[:8],
        "model_used": "Clause Alignment Engine",
        "contract_a": {"id": contract_a["id"], "title": contract_a["title"], "health_score": contract_a["health_score"]},
        "contract_b": {"id": contract_b["id"], "title": contract_b["title"], "health_score": contract_b["health_score"]},
    }
