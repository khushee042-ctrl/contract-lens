"""Generate 3 realistic multi-page sample contracts (PDF + DOCX) for hackathon demo."""

from __future__ import annotations

import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta
from pathlib import Path


def ensure_sample_contracts(samples_dir: Path) -> list[Path]:
    """Create 3 realistic sample contracts with dynamic upcoming dates for live reminders."""
    samples_dir.mkdir(parents=True, exist_ok=True)
    today = date.today()
    # Dynamic dates so the demo ALWAYS shows an urgent upcoming auto-renewal!
    eff = (today - timedelta(days=345)).isoformat()
    exp = (today + timedelta(days=20)).isoformat()  # Renews in 20 days!
    exp_nda = (today + timedelta(days=400)).isoformat()

    specs = [
        ("01_CloudPulse_SaaS_Agreement_v1.pdf", _saas_v1_pages(eff, exp)),
        ("02_CloudPulse_SaaS_Agreement_v2_Revised.pdf", _saas_v2_pages(eff, exp)),
        ("03_Apex_Mutual_NDA.pdf", _nda_pages(today.isoformat(), exp_nda)),
    ]
    created: list[Path] = []
    for filename, pages in specs:
        out_path = samples_dir / filename
        if not out_path.exists():
            _write_multipage_pdf(out_path, pages)
        created.append(out_path)

    # Also create one DOCX sample so DOCX upload can be demonstrated immediately
    docx_path = samples_dir / "04_Vendor_Support_Addendum.docx"
    if not docx_path.exists():
        _write_minimal_docx(
            docx_path,
            [
                "VENDOR SUPPORT & SLA ADDENDUM",
                f"Effective Date: {today.isoformat()} between NovaRetail Inc. (Customer) and CloudPulse Systems LLC (Vendor).",
                "1. Support Response Times: Vendor shall acknowledge Severity-1 production outages within 30 minutes and maintain 99.9% monthly uptime.",
                "2. Service Credits: If monthly uptime falls below 99.9%, Customer shall receive a 15% invoice credit upon written request within 15 days.",
                f"3. Annual Security Audit: Vendor shall deliver an updated SOC 2 Type II report by {(today + timedelta(days=25)).isoformat()} and annually thereafter.",
            ],
        )
        created.append(docx_path)
    return created


def _write_multipage_pdf(path: Path, pages: list[tuple[str, list[tuple[str, str]]]]) -> None:
    from core.pdf_writer import write_text_pdf

    write_text_pdf(path, pages)


def _write_minimal_docx(path: Path, paragraphs: list[str]) -> None:
    w_ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    doc = ET.Element(f"{{{w_ns}}}document")
    body = ET.SubElement(doc, f"{{{w_ns}}}body")
    for text in paragraphs:
        p = ET.SubElement(body, f"{{{w_ns}}}p")
        r = ET.SubElement(p, f"{{{w_ns}}}r")
        t = ET.SubElement(r, f"{{{w_ns}}}t")
        t.text = text

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", ET.tostring(doc, encoding="utf-8", xml_declaration=True))


def _saas_v1_pages(eff: str, exp: str) -> list[tuple[str, list[tuple[str, str]]]]:
    return [
        (
            "MASTER SAAS SUBSCRIPTION AGREEMENT (DRAFT v1)",
            [
                (
                    "1. PARTIES AND EFFECTIVE DATE",
                    f"This Master SaaS Subscription Agreement ('Agreement') is entered into as of {eff} ('Effective Date') by and between CloudPulse Systems LLC ('Vendor') and NovaRetail Inc. ('Customer'). Vendor provides cloud analytics software described in Order Form A.",
                ),
                (
                    "2. SUBSCRIPTION FEES AND PAYMENT TERMS",
                    "Customer shall pay Vendor an annual subscription fee of $48,000 USD, billed annually in advance ($12,000 per quarter equivalent). All invoices are due within fifteen (15) days of invoice date (Net 15). Overdue balances shall accrue interest at 2.0% per month. Vendor may increase subscription fees by up to 18% upon each renewal term without prior cap approval.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v1) - TERM & RENEWAL",
            [
                (
                    "3. TERM AND AUTOMATIC RENEWAL",
                    f"The Initial Term begins on {eff} and expires on {exp} ('Expiration Date'). THIS AGREEMENT SHALL AUTOMATICALLY RENEW FOR SUCCESSIVE ONE (1) YEAR TERMS unless Customer delivers written non-renewal notice at least sixty (60) days prior to the Expiration Date.",
                ),
                (
                    "4. TERMINATION RESTRICTIONS",
                    "Customer may NOT terminate this Agreement for convenience prior to the end of the Initial Term or any Renewal Term. Termination is permitted solely for uncured material breach following thirty (30) days written notice.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v1) - OBLIGATIONS & LIABILITY",
            [
                (
                    "5. DELIVERABLES AND REPORTING OBLIGATIONS",
                    f"5.1 Onboarding Kickoff: Customer shall designate a Technical Lead and complete data connector setup within 14 days of Effective Date.\n5.2 Usage Audit: Customer shall submit quarterly active-seat reconciliation reports within 10 business days of each quarter end.\n5.3 Compliance Certificate: Vendor shall deliver an annual PCI/security summary certificate on or before {exp}.",
                ),
                (
                    "6. LIMITATION OF LIABILITY AND INDEMNIFICATION",
                    "VENDOR'S AGGREGATE LIABILITY UNDER THIS AGREEMENT SHALL NOT EXCEED $5,000 USD. CUSTOMER'S LIABILITY FOR BREACH OF SECTION 2, CONFIDENTIALITY, OR DATA USAGE RESTRICTIONS SHALL BE UNLIMITED. Customer shall indemnify, defend, and hold Vendor harmless from all third-party claims arising out of Customer's use of the platform; Vendor provides no reciprocal indemnity.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v1) - GENERAL PROVISIONS",
            [
                (
                    "7. INTELLECTUAL PROPERTY AND GOVERNING LAW",
                    "Vendor retains all right, title, and interest in the platform and any anonymized derivative insights generated from Customer usage. This Agreement is governed by the laws of the State of Delaware.",
                ),
            ],
        ),
    ]


def _saas_v2_pages(eff: str, exp: str) -> list[tuple[str, list[tuple[str, str]]]]:
    return [
        (
            "MASTER SAAS SUBSCRIPTION AGREEMENT (REVISED DRAFT v2)",
            [
                (
                    "1. PARTIES AND EFFECTIVE DATE",
                    f"This Master SaaS Subscription Agreement ('Agreement') is entered into as of {eff} ('Effective Date') by and between CloudPulse Systems LLC ('Vendor') and NovaRetail Inc. ('Customer').",
                ),
                (
                    "2. SUBSCRIPTION FEES AND PAYMENT TERMS",
                    "Customer shall pay Vendor an annual subscription fee of $48,000 USD. All undisputed invoices are due within thirty (30) days of receipt (Net 30). Overdue balances accrue 1.0% monthly interest. Renewal fee increases are capped at 5% per year.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v2) - TERM & TERMINATION",
            [
                (
                    "3. TERM AND AUTOMATIC RENEWAL",
                    f"The Initial Term runs from {eff} to {exp}. This Agreement automatically renews for successive one-year terms unless Customer sends written notice at least thirty (30) days before Expiration Date.",
                ),
                (
                    "4. TERMINATION FOR CONVENIENCE WITH FEE",
                    "Customer may terminate this Agreement for convenience upon sixty (60) days written notice, provided Customer pays an early termination penalty equal to 25% of remaining unpaid fees for the current term.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v2) - MUTUAL LIABILITY & SLA",
            [
                (
                    "5. DELIVERABLES AND SERVICE LEVEL COMMITMENT",
                    f"5.1 Vendor shall maintain 99.9% monthly platform uptime and notify Customer of security incidents within 24 hours.\n5.2 Vendor shall deliver an annual SOC 2 Type II report on or before {exp}.\n5.3 Customer shall complete seat reconciliation quarterly.",
                ),
                (
                    "6. MUTUAL LIMITATION OF LIABILITY",
                    "EACH PARTY'S AGGREGATE LIABILITY UNDER THIS AGREEMENT SHALL BE MUTUALLY CAPPED AT THE TOTAL FEES PAID BY CUSTOMER IN THE TWELVE (12) MONTHS PRECEDING THE CLAIM ($48,000 USD). Neither party shall be liable for indirect or consequential damages.",
                ),
            ],
        ),
        (
            "CLOUDPULSE SAAS AGREEMENT (v2) - DISPUTES & DATA PRIVACY",
            [
                (
                    "7. DATA PROCESSING ADDENDUM",
                    "Vendor shall process Customer personal data strictly in accordance with Customer's instructions and applicable GDPR/CCPA data protection standards.",
                ),
                (
                    "8. MANDATORY BINDING ARBITRATION & CLASS WAIVER",
                    "ALL DISPUTES ARISING UNDER THIS AGREEMENT SHALL BE RESOLVED EXCLUSIVELY BY BINDING INDIVIDUAL ARBITRATION IN SAN FRANCISCO, CALIFORNIA. CUSTOMER WAIVES ALL RIGHTS TO A JURY TRIAL OR CLASS ACTION.",
                ),
            ],
        ),
    ]


def _nda_pages(eff: str, exp: str) -> list[tuple[str, list[tuple[str, str]]]]:
    return [
        (
            "MUTUAL NON-DISCLOSURE AGREEMENT",
            [
                (
                    "1. PURPOSE AND PARTIES",
                    f"This Mutual Non-Disclosure Agreement ('NDA') is effective as of {eff} between NovaRetail Inc. ('Party A') and Apex Logistics Partners ('Party B') for evaluating a potential supply-chain integration.",
                ),
                (
                    "2. CONFIDENTIALITY OBLIGATIONS",
                    "Each Receiving Party shall protect Confidential Information using at least the same degree of care it uses for its own confidential data (and no less than reasonable care), and shall not disclose such information to third parties except employees and advisors bound by written confidentiality duties.",
                ),
            ],
        ),
        (
            "MUTUAL NDA - TERM, RETURN OF DATA & LIABILITY",
            [
                (
                    "3. TERM AND RETURN OF MATERIALS",
                    f"This Agreement expires on {exp} (13 months from Effective Date), with confidentiality duties surviving for three (3) years thereafter. Upon written request, each party shall destroy or return all Confidential Information within fifteen (15) days.",
                ),
                (
                    "4. MUTUAL REMEDIES AND GOVERNING LAW",
                    "Neither party grants any IP license hereunder. Each party's aggregate liability for ordinary breaches is capped at $100,000 USD, excluding willful misconduct. Governed by the laws of New York.",
                ),
            ],
        ),
    ]
