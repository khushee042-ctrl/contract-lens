import { initContractVaultScene } from "/scene3d.js";
import { createPdfViewer } from "/pdfviewer.js";

const state = {
  contracts: [],
  portfolio: null,
  activeContract: null,
  pillarFilter: "ALL",
  reminders: [],
  leftMode: "3d", // "3d" | "pdf"
};

const vault3d = initContractVaultScene(document.getElementById("canvas-wrap"), {
  onInspect: handleInspect3D,
});

const pdfViewer = createPdfViewer({
  canvas: document.getElementById("pdfCanvas"),
  pageLabel: document.getElementById("pdfPageLabel"),
  quoteBanner: document.getElementById("pdfQuoteBanner"),
  prevBtn: document.getElementById("pdfPrevBtn"),
  nextBtn: document.getElementById("pdfNextBtn"),
});

document.querySelector('a[href="/api/export.ics"]')?.addEventListener("click", async (e) => {
  e.preventDefault();
  const res = await fetch("/api/export.ics", { headers: authHeaders() });
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "contractlens-deadlines.ics";
  a.click();
  URL.revokeObjectURL(a.href);
});
document.getElementById("pdfZoomInBtn").addEventListener("click", () => pdfViewer.setZoom(0.2));
document.getElementById("pdfZoomOutBtn").addEventListener("click", () => pdfViewer.setZoom(-0.2));

// Hydrate workspace label from local session (ready for Supabase Auth)
const savedOrg = localStorage.getItem("cl_workspace");
const savedEmail = localStorage.getItem("cl_user_email");
if (savedOrg) document.getElementById("workspaceNameBadge").textContent = savedOrg;
function guestId() {
  let id = localStorage.getItem("cl_guest_id");
  if (!id) { id = crypto.randomUUID(); localStorage.setItem("cl_guest_id", id); }
  return id;
}
function authHeaders() {
  const h = { "X-ContractLens-Guest": guestId() };
  const token = localStorage.getItem("cl_token");
  if (token) h["Authorization"] = "Bearer " + token;
  return h;
}
const accountLink = document.getElementById("accountLink");
if (localStorage.getItem("cl_token") && savedEmail) {
  accountLink.textContent = savedEmail.split("@")[0] + " · Sign out";
  accountLink.addEventListener("click", async (e) => {
    e.preventDefault();
    await fetch("/api/auth/logout", { method: "POST", headers: authHeaders() }).catch(() => {});
    localStorage.removeItem("cl_token");
    localStorage.removeItem("cl_user_email");
    window.location.href = "/login";
  });
} else {
  accountLink.textContent = "Guest · Sign in";
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("is-hidden");
  setTimeout(() => el.classList.add("is-hidden"), 3500);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function scoreColor(score) {
  if (score >= 80) return "var(--emerald)";
  if (score >= 55) return "var(--amber)";
  return "var(--crimson)";
}

async function api(url, opts = {}) {
  opts = { ...opts, headers: { ...authHeaders(), ...(opts.headers || {}) } };
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function switchView(viewName) {
  document.querySelectorAll(".nav-tab").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("is-active", v.id === `view-${viewName}`);
  });
  if (viewName === "review" && state.leftMode === "3d") {
    requestAnimationFrame(() => vault3d.resize());
  }
}

document.querySelectorAll(".nav-tab").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

function switchSubtab(name) {
  document.querySelectorAll(".subtab").forEach((b) => {
    b.classList.toggle("is-active", b.dataset.subtab === name);
  });
  document.querySelectorAll(".subpanel").forEach((p) => {
    p.classList.toggle("is-active", p.id === `sub-${name}`);
  });
}

document.querySelectorAll(".subtab").forEach((btn) => {
  btn.addEventListener("click", () => switchSubtab(btn.dataset.subtab));
});

function setLeftMode(mode) {
  state.leftMode = mode;
  const isPdf = mode === "pdf";
  document.getElementById("modePdfBtn").classList.toggle("is-active", isPdf);
  document.getElementById("mode3dBtn").classList.toggle("is-active", !isPdf);

  document.getElementById("pdfStage").style.display = isPdf ? "flex" : "none";
  document.getElementById("pdfControlsBar").style.display = isPdf ? "flex" : "none";
  document.getElementById("vaultStage").style.display = isPdf ? "none" : "block";
  document.getElementById("vaultControlsBar").style.display = isPdf ? "none" : "flex";

  if (!isPdf) {
    requestAnimationFrame(() => vault3d.resize());
  }
}

document.getElementById("modePdfBtn").addEventListener("click", () => setLeftMode("pdf"));
document.getElementById("mode3dBtn").addEventListener("click", () => setLeftMode("3d"));

document.querySelectorAll("[data-cam]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("[data-cam]").forEach((b) => b.classList.remove("is-active"));
    btn.classList.add("is-active");
    vault3d.setCameraPreset(btn.dataset.cam);
  });
});

document.getElementById("btn-zoom-reset").addEventListener("click", () => vault3d.setCameraPreset("vault"));

function handleInspect3D(data) {
  const card = document.getElementById("block-inspector");
  const meta = document.getElementById("insp-meta");
  const title = document.getElementById("insp-title");
  const desc = document.getElementById("insp-desc");
  const actions = document.getElementById("insp-actions");

  actions.innerHTML = "";
  card.classList.remove("is-hidden");

  if (data.kind === "contract") {
    const c = data.contract;
    meta.textContent = `${c.contract_type} · ${c.health_score}/100`;
    title.textContent = c.title;
    desc.textContent = (c.executive_summary || "").slice(0, 150);
    const btn = document.createElement("button");
    btn.className = "btn-primary";
    btn.textContent = "Open Agreement";
    btn.addEventListener("click", () => openContract(c.id, 1, "", "summary"));
    actions.appendChild(btn);
    return;
  }

  if (data.kind === "page") {
    meta.textContent = `PAGE ${data.page}`;
    title.textContent = data.section || `Page ${data.page}`;
    desc.textContent = "Open the PDF proof viewer at this exact page.";
    const btn = document.createElement("button");
    btn.className = "page-jump";
    btn.textContent = `View Page ${data.page}`;
    btn.addEventListener("click", () => {
      setLeftMode("pdf");
      jumpToPdfEvidence(data.page, "");
    });
    actions.appendChild(btn);
    return;
  }

  if (data.kind === "risk") {
    const r = data.risk;
    meta.textContent = `${r.severity.toUpperCase()} · ${r.source_page ? `Page ${r.source_page}` : "Missing"}`;
    title.textContent = r.title;
    desc.textContent = r.explanation;
    if (r.source_page) {
      const jmp = document.createElement("button");
      jmp.className = "page-jump";
      jmp.textContent = `View Page ${r.source_page}`;
      jmp.addEventListener("click", () => {
        setLeftMode("pdf");
        jumpToPdfEvidence(r.source_page, r.source_quote || "");
      });
      actions.appendChild(jmp);
    }
    const rBtn = document.createElement("button");
    rBtn.className = "btn-sm";
    rBtn.textContent = "View Redline";
    rBtn.addEventListener("click", () => switchSubtab("risks"));
    actions.appendChild(rBtn);
    return;
  }

  if (data.kind === "obligation") {
    const o = data.obligation;
    meta.textContent = `${o.owner} Duty · Page ${o.source_page || 1}`;
    title.textContent = o.action_title;
    desc.textContent = `${o.due_rule}${o.due_date ? ` (${o.due_date})` : ""}`;
    const jmp = document.createElement("button");
    jmp.className = "page-jump";
    jmp.textContent = `Page ${o.source_page || 1}`;
    jmp.addEventListener("click", () => {
      setLeftMode("pdf");
      jumpToPdfEvidence(o.source_page || 1, o.source_quote || "");
    });
    actions.appendChild(jmp);
  }
}

document.getElementById("insp-close").addEventListener("click", () => {
  document.getElementById("block-inspector").classList.add("is-hidden");
});

async function refreshAll(autoSelectFirst = false) {
  const [contractsRes, remindersRes] = await Promise.all([
    api("/api/contracts"),
    api("/api/reminders"),
  ]);
  state.contracts = contractsRes.contracts || [];
  state.portfolio = contractsRes.portfolio || {};
  state.reminders = remindersRes.reminders || [];

  renderContractsView();
  renderCompareSelectors();
  renderObligationsSection();

  if (autoSelectFirst && !state.activeContract && state.contracts.length > 0) {
    await openContract(state.contracts[0].id, 1, "", "summary", "3d");
  } else if (state.activeContract) {
    const refreshed = await api(`/api/contracts/${state.activeContract.id}`).catch(() => null);
    state.activeContract = refreshed;
    renderReviewRightPane();
    vault3d.setContractsAndActive(state.contracts, state.activeContract);
  } else {
    vault3d.setContractsAndActive(state.contracts, null);
  }
}

function renderContractsView() {
  const p = state.portfolio || {};
  document.getElementById("kpiTotal").textContent = p.total_contracts ?? 0;
  document.getElementById("kpiHealth").textContent = state.contracts.length ? `${p.avg_health_score}/100` : "—";
  document.getElementById("kpiRenewals").textContent = (p.renewals_next_30_days || []).length;
  document.getElementById("kpiObligations").textContent = p.open_obligations_count ?? 0;

  const banner = document.getElementById("urgentBanner");
  const renewals = p.renewals_next_30_days || [];
  if (renewals.length > 0) {
    banner.classList.add("visible");
    document.getElementById("urgentBannerText").innerHTML = `<strong>Renewal action required:</strong> ${escapeHtml(
      renewals.map((r) => `${r.title} (${r.days_left}d remaining)`).join(" · ")
    )}`;
  } else {
    banner.classList.remove("visible");
  }

  const query = (document.getElementById("contractSearchInput").value || "").trim().toLowerCase();
  const statusFilter = document.getElementById("contractStatusFilter").value;
  const visible = state.contracts.filter((c) => {
    const matchesText =
      !query ||
      (c.title || "").toLowerCase().includes(query) ||
      (c.filename || "").toLowerCase().includes(query);
    const matchesStatus = statusFilter === "ALL" || (c.status || "In Review") === statusFilter;
    return matchesText && matchesStatus;
  });

  const list = document.getElementById("contractsList");
  if (!visible.length) {
    list.innerHTML = state.contracts.length
      ? `<div class="empty-state">No matching agreements. Try a different search or filter.</div>`
      : `<div class="empty-state">No agreements yet. Upload a PDF or DOCX above, or <button class="btn-sm" id="loadSamplesBtn" type="button">Load sample contracts</button></div>`;
    const loadBtn = document.getElementById("loadSamplesBtn");
    if (loadBtn) {
      loadBtn.addEventListener("click", async () => {
        loadBtn.disabled = true;
        loadBtn.textContent = "Loading samples...";
        try {
          const { samples } = await api("/api/samples");
          for (const sample of samples || []) {
            await api("/api/samples/load", {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ filename: sample.filename }),
            });
          }
          showToast("Sample contracts loaded.");
          await refreshAll(true);
        } catch (err) {
          showToast(err.message);
          loadBtn.disabled = false;
          loadBtn.textContent = "Load sample contracts";
        }
      });
    }
    return;
  }

  list.innerHTML = visible
    .map(
      (c) => `
      <div class="contract-row" data-cid="${escapeHtml(c.id)}">
        <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px;">
          <div>
            <div style="display:flex; gap:6px; flex-wrap:wrap;">
              <span class="badge badge-info">${escapeHtml(c.contract_type)}</span>
              <span class="badge badge-info">${escapeHtml(c.status || "In Review")}</span>
            </div>
            <div style="font-weight:600; font-size:15px; margin-top:6px;">${escapeHtml(c.title)}</div>
            <div class="mono">${escapeHtml(c.filename)}</div>
          </div>
          <div style="text-align:right;">
            <strong style="font-size:20px; color:${scoreColor(c.health_score)};">${c.health_score}</strong>
            <div class="mono">HEALTH</div>
          </div>
        </div>
        <div style="font-size:12.5px; color:var(--muted);">${escapeHtml((c.executive_summary || "").slice(0, 130))}...</div>
        <div style="display:flex; justify-content:space-between; align-items:center; margin-top:auto;">
          <div style="display:flex; gap:6px;">
            <span class="badge ${c.high_risk_count > 0 ? "badge-high" : "badge-low"}">${c.high_risk_count} High Risk</span>
            <span class="badge badge-info">${c.open_obligations} Duties</span>
          </div>
          ${c.is_demo ? '<span class="badge badge-info">Demo</span>' : `<button class="btn-sm del-btn" data-del="${escapeHtml(c.id)}" type="button">Delete</button>`}
        </div>
      </div>`
    )
    .join("");

  list.querySelectorAll("[data-cid]").forEach((el) => {
    el.addEventListener("click", (e) => {
      if (e.target.closest(".del-btn")) return;
      openContract(el.dataset.cid, 1, "", "summary");
    });
  });

  list.querySelectorAll(".del-btn").forEach((btn) => {
    btn.addEventListener("click", async (e) => {
      e.stopPropagation();
      await api(`/api/contracts/${btn.dataset.del}`, { method: "DELETE" });
      if (state.activeContract?.id === btn.dataset.del) state.activeContract = null;
      showToast("Agreement deleted.");
      await refreshAll(true);
    });
  });
}

document.getElementById("contractSearchInput").addEventListener("input", renderContractsView);
document.getElementById("contractStatusFilter").addEventListener("change", renderContractsView);

async function openContract(contractId, jumpPage = 1, quote = "", targetSubtab = "summary", leftMode = "3d") {
  const detail = await api(`/api/contracts/${contractId}`);
  state.activeContract = detail;
  state.pillarFilter = "ALL";

  setLeftMode(leftMode);
  switchView("review");
  if (targetSubtab) switchSubtab(targetSubtab);

  renderReviewRightPane();
  vault3d.setContractsAndActive(state.contracts, detail);
  if (leftMode === "3d") {
    requestAnimationFrame(() => vault3d.resize());
  }

  await pdfViewer.loadUrl(`/api/contracts/${contractId}/pdf`, jumpPage, authHeaders());
  if (jumpPage > 1 || quote) {
    vault3d.highlightPage(jumpPage, detail);
    await pdfViewer.jumpToPage(jumpPage, quote);
  }
}

async function jumpToPdfEvidence(page, quote = "") {
  if (state.activeContract) {
    vault3d.highlightPage(page || 1, state.activeContract);
  }
  await pdfViewer.jumpToPage(page || 1, quote);
}

function renderReviewRightPane() {
  const c = state.activeContract;
  if (!c) {
    document.getElementById("reviewEmpty").style.display = "block";
    document.getElementById("reviewGrid").style.display = "none";
    return;
  }

  document.getElementById("reviewEmpty").style.display = "none";
  document.getElementById("reviewGrid").style.display = "grid";

  document.getElementById("activeMetaLine").textContent =
    `${c.contract_type} · Effective ${c.effective_date || "N/A"} · Expires ${c.expiration_date || "N/A"}` +
    (c.notice_deadline_date ? ` · Cancel By ${c.notice_deadline_date}` : "");
  document.getElementById("activeTitle").textContent = c.title;
  document.getElementById("activeStatusSelect").value = c.status || "In Review";

  const hb = document.getElementById("activeHealthBadge");
  hb.textContent = `${c.health_score}/100`;
  hb.style.color = scoreColor(c.health_score);

  const maxPage = Math.max(1, ...((c.chunks || []).map((ch) => ch.page_number || 1)));
  const quickPagesEl = document.getElementById("pdfQuickPages");
  quickPagesEl.innerHTML = Array.from({ length: Math.min(6, maxPage) }, (_, idx) => {
    const p = idx + 1;
    return `<button class="page-jump pdf-qpage" data-qp="${p}" type="button">P${p}</button>`;
  }).join("");
  quickPagesEl.querySelectorAll(".pdf-qpage").forEach((btn) => {
    btn.addEventListener("click", () => jumpToPdfEvidence(Number(btn.dataset.qp), ""));
  });

  // SUBTAB 1: SUMMARY
  const partiesHtml = (c.parties || [])
    .map(
      (p) => `<div class="item-card" style="display:flex; justify-content:space-between; align-items:center;">
        <div><strong>${escapeHtml(p.name)}</strong> <span class="mono">(${escapeHtml(p.role)})</span></div>
        <button class="page-jump" data-page="${p.page || 1}">Page ${p.page || 1}</button>
      </div>`
    )
    .join("");

  const paymentsHtml = (c.payment_terms || [])
    .map(
      (pt) => `<div class="item-card">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <strong>${pt.amount != null ? `${escapeHtml(pt.currency)} ${pt.amount.toLocaleString()}` : escapeHtml(pt.currency)} (${escapeHtml(pt.frequency)})</strong>
          <button class="page-jump" data-page="${pt.source_page || 1}" data-quote="${escapeHtml(pt.source_quote || "")}">Page ${pt.source_page || 1}</button>
        </div>
        <div class="mono" style="margin-top:4px;">Due: ${escapeHtml(pt.due_rule)}${pt.late_fee ? ` · Late fee: ${escapeHtml(pt.late_fee)}` : ""}</div>
        <div class="quote-box">"${escapeHtml(pt.source_quote || "")}"</div>
      </div>`
    )
    .join("");

  document.getElementById("sub-summary").innerHTML = `
    <div class="item-card">
      <div style="font-size:13.5px; line-height:1.6;">${escapeHtml(c.executive_summary)}</div>
      <div class="mono" style="margin-top:10px;">Playbook Audit Complete · Grounded with Page Citations</div>
    </div>
    <div class="section-title" style="margin-top:16px;">Parties</div>
    ${partiesHtml || '<div class="mono">None extracted</div>'}
    <div class="section-title" style="margin-top:16px;">Payment Terms</div>
    ${paymentsHtml || '<div class="mono">None specified</div>'}
  `;

  // SUBTAB 2: RISKS
  const pillars = ["ALL", "Liability", "Renewal", "Termination", "Payment", "Privacy", "IP"];
  const filteredRisks = (c.risks || []).filter((r) => state.pillarFilter === "ALL" || r.pillar === state.pillarFilter);

  document.getElementById("sub-risks").innerHTML = `
    <div class="pillar-bar">
      ${pillars
        .map(
          (p) => `<button class="pillar-btn ${state.pillarFilter === p ? "active" : ""}" data-pillar="${p}" type="button">${p}</button>`
        )
        .join("")}
    </div>
    ${
      filteredRisks.length
        ? filteredRisks
            .map(
              (r) => `<div class="item-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
            <div style="display:flex; gap:6px; flex-wrap:wrap;">
              <span class="badge badge-${escapeHtml(r.severity)}">${escapeHtml(r.severity)}</span>
              <span class="badge badge-info">${r.kind === "missing_clause" ? "Missing Clause" : escapeHtml(r.pillar)}</span>
              ${r.consensus_verified ? `<span class="badge badge-groq">Dual-Verified</span>` : ""}
            </div>
            <div style="display:flex; gap:6px;">
              ${r.source_page ? `<button class="page-jump" data-page="${r.source_page}" data-quote="${escapeHtml(r.source_quote || "")}">Page ${r.source_page}</button>` : ""}
              <button class="btn-sm redline-btn" data-risk="${escapeHtml(r.id)}" type="button">Draft Email</button>
            </div>
          </div>
          <div style="font-weight:600; font-size:14px; margin-top:8px;">${escapeHtml(r.title)}</div>
          <div style="font-size:13px; color:var(--muted); margin-top:4px;">${escapeHtml(r.explanation)}</div>
          ${r.source_quote ? `<div class="quote-box">"${escapeHtml(r.source_quote)}"</div>` : ""}
          <div class="redline-box"><strong>Suggested Redline:</strong> ${escapeHtml(r.suggested_redline)}</div>
        </div>`
            )
            .join("")
        : `<div class="empty-state">No risks in this category.</div>`
    }
  `;

  // SUBTAB 3: DUTIES
  const obs = c.obligations || [];
  document.getElementById("sub-duties").innerHTML = obs.length
    ? obs
        .map(
          (o) => `<div class="item-card" style="display:flex; justify-content:space-between; align-items:flex-start; gap:10px;">
        <div style="display:flex; gap:10px; align-items:flex-start;">
          <input type="checkbox" class="ob-toggle" data-ob="${escapeHtml(o.id)}" ${o.status === "completed" ? "checked" : ""} style="margin-top:4px;" />
          <div>
            <div style="font-weight:600; font-size:13.5px; ${o.status === "completed" ? "text-decoration:line-through; color:var(--muted);" : ""}">${escapeHtml(o.action_title)}</div>
            <div class="mono" style="margin-top:2px;">${escapeHtml(o.owner)} · ${escapeHtml(o.due_rule)} ${o.due_date ? `(${escapeHtml(o.due_date)})` : ""}</div>
            ${o.source_quote ? `<div class="quote-box">"${escapeHtml(o.source_quote)}"</div>` : ""}
          </div>
        </div>
        <button class="page-jump" data-page="${o.source_page || 1}" data-quote="${escapeHtml(o.source_quote || "")}">Page ${o.source_page || 1}</button>
      </div>`
        )
        .join("")
    : `<div class="empty-state">No obligations extracted.</div>`;

  document.querySelectorAll("#view-review .pillar-btn").forEach((b) => {
    b.addEventListener("click", () => {
      state.pillarFilter = b.dataset.pillar;
      renderReviewRightPane();
    });
  });

  document.querySelectorAll("#view-review .right-body .page-jump").forEach((btn) => {
    btn.addEventListener("click", () => {
      setLeftMode("pdf");
      jumpToPdfEvidence(Number(btn.dataset.page || 1), btn.dataset.quote || "");
    });
  });

  document.querySelectorAll(".redline-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      btn.textContent = "Drafting...";
      try {
        const res = await api(`/api/risks/${btn.dataset.risk}/redline-email`, { method: "POST" });
        document.getElementById("emailSubject").value = res.subject || "";
        document.getElementById("emailBody").value = res.body || "";
        document.getElementById("emailModal").classList.add("open");
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
        btn.textContent = "Draft Email";
      }
    });
  });

  document.querySelectorAll("#sub-duties .ob-toggle").forEach((cb) => {
    cb.addEventListener("change", async () => {
      try { await api(`/api/obligations/${cb.dataset.ob}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: cb.checked ? "completed" : "pending" }),
      }); } catch (err) { showToast(err.message); }
      await refreshAll();
    });
  });
}

document.getElementById("activeStatusSelect").addEventListener("change", async (e) => {
  if (!state.activeContract) return;
  try {
    await api(`/api/contracts/${state.activeContract.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status: e.target.value }),
    });
    showToast(`Status updated to ${e.target.value}`);
  } catch (err) { showToast(err.message); }
  await refreshAll();
});

function renderCompareSelectors() {
  const selA = document.getElementById("compareSelectA");
  const selB = document.getElementById("compareSelectB");
  const opts = state.contracts
    .map((c) => `<option value="${escapeHtml(c.id)}">${escapeHtml(c.title)} (${escapeHtml(c.filename)})</option>`)
    .join("");
  selA.innerHTML = opts;
  selB.innerHTML = opts;
  if (state.contracts.length >= 2) {
    selA.selectedIndex = 0;
    selB.selectedIndex = 1;
  }
}

document.getElementById("runCompareBtn").addEventListener("click", async () => {
  const idA = document.getElementById("compareSelectA").value;
  const idB = document.getElementById("compareSelectB").value;
  const btn = document.getElementById("runCompareBtn");
  const out = document.getElementById("compareResult");
  btn.disabled = true;
  btn.textContent = "Comparing...";
  try {
    const res = await api("/api/compare", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ contract_a_id: idA, contract_b_id: idB }),
    });
    const cls =
      res.net_risk_change === "Risk Decreased"
        ? "badge-low"
        : res.net_risk_change === "Risk Increased"
        ? "badge-high"
        : "badge-medium";

    out.innerHTML = `
      <div class="item-card">
        <span class="badge ${cls}">${escapeHtml(res.net_risk_change)}</span>
        <div style="font-size:13px; margin-top:8px;">${escapeHtml(res.executive_summary)}</div>
      </div>
      ${(res.changes || [])
        .map(
          (ch) => `<div class="item-card">
          <div style="display:flex; justify-content:space-between; align-items:center; gap:6px; flex-wrap:wrap;">
            <strong>${escapeHtml(ch.topic)}</strong>
            <div style="display:flex; gap:5px;">
              <span class="badge badge-${escapeHtml(ch.business_impact)}">${escapeHtml(ch.business_impact)}</span>
              ${ch.v1_page ? `<button class="page-jump cmp-j" data-cid="${escapeHtml(res.contract_a.id)}" data-page="${ch.v1_page}" data-quote="${escapeHtml(ch.v1_quote || "")}">v1 P.${ch.v1_page}</button>` : ""}
              ${ch.v2_page ? `<button class="page-jump cmp-j" data-cid="${escapeHtml(res.contract_b.id)}" data-page="${ch.v2_page}" data-quote="${escapeHtml(ch.v2_quote || "")}">v2 P.${ch.v2_page}</button>` : ""}
            </div>
          </div>
          <div style="font-size:12.5px; color:var(--muted); margin-top:6px;">${escapeHtml(ch.summary)}</div>
        </div>`
        )
        .join("")}
    `;
    out.querySelectorAll(".cmp-j").forEach((b) => {
      b.addEventListener("click", () => {
        openContract(b.dataset.cid, Number(b.dataset.page), b.dataset.quote, "summary", "pdf");
      });
    });
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Compare";
  }
});

function renderObligationsSection() {
  const filter = document.getElementById("obFilterSelect").value;
  const obs = state.portfolio?.all_obligations || [];
  const filtered = obs.filter((o) => {
    if (filter === "all") return true;
    if (filter === "Us" || filter === "Counterparty") return o.owner === filter;
    return o.status === filter;
  });

  document.getElementById("allObligationsList").innerHTML = filtered.length
    ? filtered
        .map(
          (o) => `<div class="item-card" style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
          <div>
            <div style="font-weight:600; font-size:13px; ${o.status === "completed" ? "text-decoration:line-through; color:var(--muted);" : ""}">${escapeHtml(o.action_title)}</div>
            <div class="mono">${escapeHtml(o.contract_title)} · ${escapeHtml(o.owner)} · ${escapeHtml(o.due_rule)} ${o.due_date ? `(${escapeHtml(o.due_date)})` : ""}</div>
          </div>
          <button class="btn-sm ob-btn" data-ob="${escapeHtml(o.id)}" data-next="${o.status === "completed" ? "pending" : "completed"}" type="button">${o.status === "completed" ? "Reopen" : "Done"}</button>
        </div>`
        )
        .join("")
    : `<div class="empty-state" style="padding:20px;">No matching obligations.</div>`;

  document.querySelectorAll(".ob-btn").forEach((b) => {
    b.addEventListener("click", async () => {
      try { await api(`/api/obligations/${b.dataset.ob}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: b.dataset.next }),
      }); } catch (err) { showToast(err.message); }
      await refreshAll();
    });
  });

  document.getElementById("allRemindersList").innerHTML = state.reminders.length
    ? state.reminders
        .map(
          (r) => `<div class="item-card">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span class="badge ${r.sent ? "badge-low" : "badge-medium"}">${r.sent ? "Active" : "Scheduled"}</span>
            <span class="mono">${escapeHtml(r.trigger_date)}</span>
          </div>
          <div style="font-size:12.5px; margin-top:6px;">${escapeHtml(r.message)}</div>
        </div>`
        )
        .join("")
    : `<div class="empty-state" style="padding:20px;">No reminders due within 30 days.</div>`;
}

document.getElementById("obFilterSelect").addEventListener("change", renderObligationsSection);
document.getElementById("bannerGoAlertsBtn").addEventListener("click", () => switchView("compare"));

document.getElementById("runReminderBtn").addEventListener("click", async () => {
  const res = await api("/api/reminders/run-check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({}),
  });
  showToast(`Checked deadlines through ${res.checked_up_to}: ${res.due_count} active`);
  await refreshAll();
});

// Chat
async function sendChat(overrideQuestion = null) {
  const inp = document.getElementById("chatInput");
  const question = (overrideQuestion ?? inp.value).trim();
  if (!question) return;
  if (!overrideQuestion) inp.value = "";

  const scope = document.querySelector('input[name="chatScope"]:checked')?.value;
  const contractId = scope === "active" && state.activeContract ? state.activeContract.id : null;
  const box = document.getElementById("chatMessages");
  box.innerHTML += `<div class="chat-msg user">${escapeHtml(question)}</div>`;
  const loadId = `chat_${Date.now()}`;
  box.innerHTML += `<div class="chat-msg ai" id="${loadId}">Reviewing clauses...</div>`;
  box.scrollTop = box.scrollHeight;

  try {
    const res = await api("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, contract_id: contractId }),
    });
    const cits = (res.citations || [])
      .map(
        (cit) =>
          `<button class="page-jump chat-cit" data-cid="${escapeHtml(cit.contract_id || contractId || "")}" data-page="${cit.page || 1}" data-quote="${escapeHtml(cit.quote || "")}">${escapeHtml(cit.contract_title || "Doc")} · Page ${cit.page || 1}</button>`
      )
      .join(" ");
    document.getElementById(loadId).innerHTML = `
      <div class="mono" style="margin-bottom:4px;">Grounded in contract · Verified</div>
      <div style="white-space:pre-wrap;">${escapeHtml(res.answer)}</div>
      ${cits ? `<div style="display:flex; gap:6px; flex-wrap:wrap; margin-top:8px;">${cits}</div>` : ""}
    `;
    box.querySelectorAll(".chat-cit").forEach((b) => {
      b.addEventListener("click", () => {
        const cid = b.dataset.cid;
        const pg = Number(b.dataset.page || 1);
        const qt = b.dataset.quote || "";
        if (state.activeContract?.id === cid) {
          setLeftMode("pdf");
          jumpToPdfEvidence(pg, qt);
        } else if (cid) {
          openContract(cid, pg, qt, "summary", "pdf");
        }
      });
    });
  } catch (err) {
    document.getElementById(loadId).textContent = `Unable to answer: ${err.message}`;
  }
  box.scrollTop = box.scrollHeight;
}

document.querySelectorAll(".prompt-chip").forEach((chip) => {
  chip.addEventListener("click", () => sendChat(chip.dataset.q));
});
document.getElementById("chatSendBtn").addEventListener("click", () => sendChat());
document.getElementById("chatInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") sendChat();
});

// File Upload
async function uploadContractFile(file) {
  const row = document.getElementById("pipelineRow");
  const txt = document.getElementById("pipelineStatusText");
  const msgs = [
    "Parsing agreement pages and clauses...",
    "Extracting parties, fees, and obligations...",
    "Auditing against company legal playbook...",
    "Indexing clauses and scheduling renewal reminders...",
  ];
  let idx = 0;
  row.style.display = "block";
  txt.textContent = msgs[0];
  const timer = setInterval(() => {
    idx = Math.min(3, idx + 1);
    txt.textContent = msgs[idx];
  }, 1700);

  try {
    const form = new FormData();
    form.append("file", file);
    const detail = await api("/api/contracts/upload", { method: "POST", body: form });
    showToast(`Analyzed "${detail.title}" (${detail.health_score}/100)`);
    await refreshAll();
    await openContract(detail.id, 1, "", "summary");
  } catch (err) {
    showToast(err.message);
  } finally {
    clearInterval(timer);
    row.style.display = "none";
  }
}

const dropzone = document.getElementById("dropzone");
const fileInput = document.getElementById("fileInput");
dropzone.addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  if (fileInput.files?.[0]) uploadContractFile(fileInput.files[0]);
  fileInput.value = "";
});
dropzone.addEventListener("dragover", (e) => {
  e.preventDefault();
  dropzone.classList.add("drag");
});
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("drag"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("drag");
  if (e.dataTransfer.files?.[0]) uploadContractFile(e.dataTransfer.files[0]);
});

// Playbook Policy Modal
document.getElementById("openPlaybookBtn").addEventListener("click", async () => {
  const pb = await api("/api/playbook");
  document.getElementById("pbNoticeDays").value = pb.max_notice_days ?? 30;
  document.getElementById("pbUpliftPct").value = pb.max_renewal_uplift_pct ?? 5;
  document.getElementById("pbReqCap").checked = Boolean(pb.require_liability_cap);
  document.getElementById("pbReqDpa").checked = Boolean(pb.require_dpa);
  document.getElementById("pbReqTerm").checked = Boolean(pb.require_termination_convenience);
  document.getElementById("playbookModal").classList.add("open");
});

document.getElementById("closePlaybookBtn").addEventListener("click", () => {
  document.getElementById("playbookModal").classList.remove("open");
});

document.getElementById("savePlaybookBtn").addEventListener("click", async () => {
  await api("/api/playbook", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      max_notice_days: Number(document.getElementById("pbNoticeDays").value || 30),
      max_renewal_uplift_pct: Number(document.getElementById("pbUpliftPct").value || 5),
      require_liability_cap: document.getElementById("pbReqCap").checked,
      require_dpa: document.getElementById("pbReqDpa").checked,
      require_termination_convenience: document.getElementById("pbReqTerm").checked,
    }),
  });
  document.getElementById("playbookModal").classList.remove("open");
  showToast("Company playbook updated.");
});

// Redline Email Modal
document.getElementById("closeEmailBtn").addEventListener("click", () => {
  document.getElementById("emailModal").classList.remove("open");
});
document.getElementById("copyEmailBtn").addEventListener("click", async () => {
  const txt = `Subject: ${document.getElementById("emailSubject").value}\n\n${document.getElementById("emailBody").value}`;
  await navigator.clipboard.writeText(txt);
  showToast("Email copied to clipboard.");
});

// Boot
await refreshAll(true);
