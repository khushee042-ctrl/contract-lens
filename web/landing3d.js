import * as THREE from "/vendor/three/three.module.min.js";

function makeGlassSheetTexture(pageLabel, highlightColor) {
  const canvas = document.createElement("canvas");
  canvas.width = 420;
  canvas.height = 540;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = "rgba(18, 21, 28, 0.88)";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  ctx.strokeStyle = "rgba(201, 169, 110, 0.35)";
  ctx.lineWidth = 4;
  ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);

  ctx.fillStyle = "#C9A96E";
  ctx.font = "600 22px ui-monospace, Menlo, monospace";
  ctx.fillText(pageLabel, 26, 48);

  for (let i = 0; i < 8; i++) {
    const y = 96 + i * 46;
    ctx.fillStyle = i === 3 || i === 6 ? highlightColor : "rgba(156, 163, 175, 0.2)";
    const w = i === 3 || i === 6 ? 340 : 220 + ((i * 53) % 130);
    ctx.fillRect(26, y, w, i === 3 || i === 6 ? 16 : 10);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

const PREVIEW_MODES = {
  audit: {
    health: "45 / 100",
    good: false,
    status: "Detected 2 high risks, 1 missing protection, and 1 urgent 20-day renewal.",
    items: [
      { cls: "high", tag: "PAGE 3 · HIGH RISK", name: "Unlimited Customer Liability vs. $5k Vendor Cap" },
      { cls: "high", tag: "PAGE 2 · HIGH RISK", name: "60-Day Auto-Renewal Lock-In ($48,000/yr)" },
      { cls: "med", tag: "MISSING CLAUSE", name: "No Data Processing Addendum or Uptime SLA" },
      { cls: "safe", tag: "REMINDER QUEUED", name: "20-day cancellation alert + .ics ready" },
    ],
  },
  compare: {
    health: "78 / 100",
    good: true,
    status: "Clause-aligned comparison across Draft v1 and Draft v2.",
    items: [
      { cls: "safe", tag: "IMPROVED · PAGE 3", name: "Liability mutually capped at 12 months fees ($48k)" },
      { cls: "safe", tag: "IMPROVED · PAGE 2", name: "Auto-renewal notice reduced 60d → 30d" },
      { cls: "high", tag: "ADDED TRAP · PAGE 4", name: "Mandatory Binding Arbitration & Class Waiver" },
      { cls: "med", tag: "MODIFIED · PAGE 2", name: "Termination for convenience adds 25% exit fee" },
    ],
  },
  chat: {
    health: "CITED",
    good: true,
    status: "Grounded answers cite exact source pages.",
    items: [
      { cls: "safe", tag: "QUESTION", name: "\"When is our latest cancellation deadline?\"" },
      { cls: "med", tag: "ANSWER · PAGE 2", name: "60 days prior to expiration (20 days left; $48k/yr)." },
      { cls: "safe", tag: "PROOF SYNC", name: "Clicking Page 2 opens the PDF straight to Section 3." },
    ],
  },
};

function renderPreviewMode(mode) {
  const data = PREVIEW_MODES[mode] || PREVIEW_MODES.audit;
  const pill = document.getElementById("previewHealthNum");
  const status = document.getElementById("preview-status");
  const body = document.getElementById("preview-body");
  if (!body) return;

  if (pill) {
    pill.textContent = data.health;
    pill.classList.toggle("is-good", Boolean(data.good));
  }
  if (status) status.textContent = data.status;

  body.innerHTML = data.items
    .map(
      (it) => `<div class="p-row">
        <span class="p-dot ${it.cls}"></span>
        <div>
          <div class="p-tag">${it.tag}</div>
          <div class="p-name">${it.name}</div>
        </div>
      </div>`
    )
    .join("");
}

renderPreviewMode("audit");

const SCROLL_KEYFRAMES = [
  { t: 0.0, cam: [3.4, 2.2, 5.5], rotY: -0.22, scanSpeed: 0.9 },
  { t: 0.35, cam: [-3.4, 2.8, 4.9], rotY: 0.32, scanSpeed: 1.2 },
  { t: 0.7, cam: [0.4, 4.5, 3.4], rotY: 0.0, scanSpeed: 1.5 },
  { t: 1.0, cam: [2.6, 1.9, 5.0], rotY: -0.35, scanSpeed: 1.1 },
];

function sampleKeyframe(progress) {
  const p = Math.max(0, Math.min(1, progress));
  for (let i = 0; i < SCROLL_KEYFRAMES.length - 1; i++) {
    const a = SCROLL_KEYFRAMES[i];
    const b = SCROLL_KEYFRAMES[i + 1];
    if (p >= a.t && p <= b.t) {
      const k = (p - a.t) / (b.t - a.t || 1);
      const s = k * k * (3 - 2 * k);
      return {
        cam: a.cam.map((v, idx) => v + (b.cam[idx] - v) * s),
        rotY: a.rotY + (b.rotY - a.rotY) * s,
        scanSpeed: a.scanSpeed + (b.scanSpeed - a.scanSpeed) * s,
      };
    }
  }
  return SCROLL_KEYFRAMES[SCROLL_KEYFRAMES.length - 1];
}

const container = document.getElementById("landing-3d-bg");
let renderer = null;
try {
  if (container) renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
} catch (err) {
  console.warn("Landing 3D unavailable, continuing without it.", err);
}
if (container && renderer) {
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(44, window.innerWidth / window.innerHeight, 0.1, 60);
  camera.position.set(3.4, 2.2, 5.5);

  scene.add(new THREE.AmbientLight(0xfff8eb, 1.1));
  const rimLight = new THREE.PointLight(0xc9a96e, 16, 18);
  rimLight.position.set(3.0, 4.0, 4.0);
  scene.add(rimLight);

  const rig = new THREE.Group();
  scene.add(rig);

  const grid = new THREE.GridHelper(12, 20, 0x2a251d, 0x161922);
  grid.position.y = -1.7;
  rig.add(grid);

  const sheets = [
    { label: "PAGE 1 · PARTIES & FEES", hi: "rgba(201, 169, 110, 0.55)", x: -2.1, y: 0.15, z: 0.45, ry: 0.24 },
    { label: "PAGE 2 · AUTO-RENEWAL 60D", hi: "rgba(225, 29, 72, 0.65)", x: -0.7, y: 0.25, z: 0.05, ry: 0.08 },
    { label: "PAGE 3 · LIABILITY CAP", hi: "rgba(225, 29, 72, 0.72)", x: 0.7, y: 0.25, z: 0.05, ry: -0.08 },
    { label: "PAGE 4 · GOVERNING LAW", hi: "rgba(16, 185, 129, 0.55)", x: 2.1, y: 0.15, z: 0.45, ry: -0.24 },
  ];

  const sheetMeshes = sheets.map((s) => {
    const matFront = new THREE.MeshStandardMaterial({
      map: makeGlassSheetTexture(s.label, s.hi),
      transparent: true,
      opacity: 0.9,
      roughness: 0.24,
      metalness: 0.16,
    });
    const edge = new THREE.MeshStandardMaterial({ color: 0x26221b });
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(1.18, 1.52, 0.04),
      [edge, edge, edge, edge, matFront, edge]
    );
    mesh.position.set(s.x, s.y, s.z);
    mesh.rotation.x = -0.14;
    mesh.rotation.y = s.ry;
    rig.add(mesh);
    return mesh;
  });

  const lensRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.85, 0.022, 16, 80),
    new THREE.MeshBasicMaterial({ color: 0xc9a96e, transparent: true, opacity: 0.85 })
  );
  lensRing.rotation.x = Math.PI / 2;
  lensRing.position.y = -0.75;
  rig.add(lensRing);

  let scanBoost = 0;
  document.querySelectorAll(".ptab").forEach((btn) => {
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => {
      document.querySelectorAll(".ptab").forEach((b) => b.classList.remove("is-active"));
      btn.classList.add("is-active");
      renderPreviewMode(btn.dataset.mode);
      scanBoost = 1.0;
    });
  });

  function resize() {
    renderer.setSize(window.innerWidth, window.innerHeight);
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.fov = camera.aspect < 0.85 ? 62 : 44;
    camera.updateProjectionMatrix();
  }
  resize();
  window.addEventListener("resize", resize);

  let clock = 0;
  function animate() {
    requestAnimationFrame(animate);
    clock += 0.016;
    const docH = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
    const kf = sampleKeyframe(window.scrollY / docH);

    camera.position.lerp(new THREE.Vector3(...kf.cam), 0.07);
    camera.lookAt(0, 0, 0);

    scanBoost = Math.max(0, scanBoost - 0.012);
    const scanX = Math.sin(clock * (kf.scanSpeed + scanBoost * 2.2)) * 2.15;
    lensRing.position.x = scanX;

    rig.rotation.y += (kf.rotY + Math.sin(clock * 0.2) * 0.1 - rig.rotation.y) * 0.05;

    sheetMeshes.forEach((m, i) => {
      const dist = Math.abs(m.position.x - scanX);
      const active = dist < 0.72;
      m.material[4].emissive.setHex(active ? 0x3b2f1b : 0x000000);
      m.position.y = sheets[i].y + (active ? 0.14 : 0) + Math.sin(clock * 0.9 + i) * 0.03;
    });

    renderer.render(scene, camera);
  }
  animate();
}

document.querySelectorAll(".ptab").forEach((btn) => {
  if (btn.dataset.bound) return;
  btn.dataset.bound = "1";
  btn.addEventListener("click", () => {
    document.querySelectorAll(".ptab").forEach((b) => b.classList.remove("is-active"));
    btn.classList.add("is-active");
    renderPreviewMode(btn.dataset.mode);
  });
});
