<div align="center">

# 🔍 ContractLens

### Contract intelligence that catches risk — before it costs you.

**AI contract review & obligation tracking agent** that turns PDF/DOCX contracts into
executive summaries, risky-clause audits, trackable obligations and deadline alerts,
with every answer backed by a clickable page citation.

![Python](https://img.shields.io/badge/Python-3.11+-3776AB?logo=python&logoColor=white)
![Three.js](https://img.shields.io/badge/Three.js-3D%20UI-000000?logo=three.js&logoColor=white)
![Gemini](https://img.shields.io/badge/Google%20Gemini-AI-8E75B2?logo=google&logoColor=white)
![Render](https://img.shields.io/badge/Render-Live-46E3B7?logo=render&logoColor=black)

</div>

---

## 📸 Screenshots

**Landing — contract intelligence that catches risk before it renews**

![ContractLens landing page](docs/screenshots/landing.png)

**Studio — 3D contract vault with executive summary, parties and page citations**

![ContractLens studio workspace](docs/screenshots/studio.png)

**Sign in to your workspace**

![ContractLens login](docs/screenshots/login.png)

## 🚨 The problem

Businesses lose money to contracts nobody re-reads: silent auto-renewals, uncapped
liability, missing termination clauses, and obligations buried on page 14.
A human review takes hours. The deadline doesn't wait.

## 💡 What ContractLens does

Upload a contract (or click a 1-click demo) and ContractLens gives you:

- 📋 **Executive summary** — parties, payment terms, key dates, in plain language
- ⚠️ **Risky & missing clause audit** — unlimited liability, auto-renewal traps,
  no termination-for-convenience, no data-privacy SLA — flagged with severity
- ✅ **Obligations & alerts** — every commitment extracted, with exact
  cancellation deadlines (`expiry − notice days`) and 90/60/30/7-day reminders
- 📊 **Contract Health Score** — deterministic 0–100 score, not AI guesswork
- 🔀 **Version compare** — semantic v1-vs-v2 diff that catches a sneaky new
  arbitration clause even when other terms improved
- 💬 **Grounded Q&A** — ask the portfolio copilot anything; answers cite
  `[Page X]` and clicking jumps the built-in PDF viewer to the proof
- ✉️ **Negotiation email drafting** — ready-to-send redline email for any risky clause
- 📅 **Deadline export** — obligations as a calendar (`.ics`) file

## 🧠 How it works

| Layer | What runs there |
|---|---|
| Fast extraction | Gemini Flash — metadata, parties, payment terms, obligations, summaries, PDF OCR fallback |
| Deep audit | Gemini Pro — playbook risk & missing-clause audit, version comparison, email drafting |
| Consensus check | Groq Llama-3.3 independently verifies high-risk findings |
| Grounded search | Embeddings + HuggingFace cross-encoder reranking for cited Q&A |
| Guardrails | Deterministic Python — calendar math, milestone reminders, health scoring |
| No-key mode | Built-in heuristic fallback, so the demo runs even without API keys |

## 🎨 Interface

- **3D Neural Core & Risk Constellation** (Three.js) — see contract risk as a living 3D scene
- **Split-screen PDF proof viewer** (pdf.js) — click any citation, land on the exact page
- Landing page, studio workspace and login, all served by one Python server

## 🛠️ Tech stack

- **Backend:** Python standard library (`ThreadingHTTPServer`) — zero framework lock-in
- **AI:** Google Gemini, Groq, HuggingFace Inference
- **Frontend:** Vanilla JS, Three.js, pdf.js
- **Storage:** SQLite
- **Hosting:** Render (free tier)

## ▶️ Run locally

```bash
pip install -r requirements.txt
cp .env.example .env   # add your keys, or enter them in-app under "AI Keys"
python3 server.py --port 8080
```

Open `http://127.0.0.1:8080` and click any **1-Click Demo Contract**
(`CloudPulse SaaS v1/v2`, `Apex Mutual NDA`, `Vendor Support Addendum`).

### Environment variables

| Name | Required? | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | Recommended | Main AI pipeline (heuristic fallback runs without it) |
| `GROQ_API_KEY` | Optional | Independent consensus verification |
| `HF_API_TOKEN` | Optional | Q&A reranking |

Keys can also be entered directly in the app under **AI Keys** — never commit real keys.

## 📁 Project structure

```
contract-lens/
├── server.py            # HTTP server + REST API
├── core/
│   ├── ai_pipeline.py   # Gemini/Groq/HF multi-model pipeline
│   ├── comparator.py    # Semantic version comparison
│   ├── dates_and_scores.py  # Deadline math + health score
│   ├── doc_processor.py / docx_parser.py / pdf_writer.py
│   ├── exporter.py      # .ics deadline export
│   ├── local_fallback.py    # No-key heuristic engine
│   ├── reminders.py     # Obligation reminder checks
│   ├── sample_generator.py  # Demo contracts, generated at start
│   └── storage.py       # SQLite storage
├── web/                 # Landing, studio, login, 3D scene, PDF viewer
├── tests/               # Unit tests
└── render.yaml          # Render deploy config
```

## 🎤 3-minute demo flow

1. **Hook:** silent auto-renewals and uncapped liability cost real money.
2. Open **CloudPulse SaaS v1** — health score, 3D risk scene, risky + missing clauses.
3. Click **[Page 3]** — PDF viewer jumps to Unlimited Liability. Draft the negotiation email.
4. **Obligations & Alerts** — run the reminder check, see the urgent renewal deadline.
5. Load **v2**, run **Version Compare** — catch the new Mandatory Arbitration clause.
   Ask the copilot a question and follow its page citations.

## 👥 Makers

ContractLens is built by two equal main makers, with equal credit and equal ownership:

- [@khushee042-ctrl](https://github.com/khushee042-ctrl)
- [@nishikasingh158-cell](https://github.com/nishikasingh158-cell)

Made by @khushee042-ctrl & @nishikasingh158-cell.

---

<div align="center">

**ContractLens** — read the fine print, before the fine print reads you.

</div>
