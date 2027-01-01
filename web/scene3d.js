import * as THREE from "/vendor/three/three.module.min.js";
import { OrbitControls } from "/vendor/three/OrbitControls.js";

const CAMERA_PRESETS = {
  vault: { pos: new THREE.Vector3(3.8, 3.4, 5.4), target: new THREE.Vector3(0.0, 0.5, 0.1) },
  pages: { pos: new THREE.Vector3(0.0, 2.05, 3.75), target: new THREE.Vector3(0.0, 0.62, 0.35) },
  radar: { pos: new THREE.Vector3(-2.8, 2.8, 4.1), target: new THREE.Vector3(0.0, 0.4, 0.2) },
};

function makeMonolithTexture(contract, isSelected) {
  const canvas = document.createElement("canvas");
  canvas.width = 420;
  canvas.height = 520;
  const ctx = canvas.getContext("2d");

  const accent =
    contract.health_score >= 80 ? "#10B981" : contract.health_score >= 55 ? "#D97706" : "#E11D48";

  ctx.fillStyle = isSelected ? "#191D27" : "#12151C";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  ctx.fillStyle = accent;
  ctx.fillRect(0, 0, canvas.width, 14);

  ctx.strokeStyle = isSelected ? "#C9A96E" : "rgba(255,255,255,0.12)";
  ctx.lineWidth = isSelected ? 10 : 5;
  ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);

  ctx.fillStyle = "#C9A96E";
  ctx.font = "600 26px ui-monospace, Menlo, monospace";
  ctx.fillText(String(contract.contract_type || "DOC").toUpperCase(), 24, 64);

  ctx.fillStyle = accent;
  ctx.textAlign = "right";
  ctx.fillText(`${contract.health_score}/100`, canvas.width - 24, 64);
  ctx.textAlign = "left";

  ctx.fillStyle = "#F4F1EA";
  ctx.font = "600 32px Georgia, serif";
  const words = String(contract.title || "Contract").split(/\s+/);
  let line = "";
  let y = 148;
  for (const w of words) {
    const test = line ? `${line} ${w}` : w;
    if (ctx.measureText(test).width > 368) {
      ctx.fillText(line, 24, y);
      line = w;
      y += 42;
      if (y > 310) break;
    } else {
      line = test;
    }
  }
  if (line && y <= 330) ctx.fillText(line, 24, y);

  ctx.fillStyle = "rgba(201,169,110,0.08)";
  ctx.fillRect(14, canvas.height - 86, canvas.width - 28, 70);
  ctx.fillStyle = "#E5E0D5";
  ctx.font = "600 22px ui-monospace, Menlo, monospace";
  ctx.fillText(
    `${contract.high_risk_count || 0} HIGH · ${contract.open_obligations || 0} DUTIES`,
    26,
    canvas.height - 42
  );

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function makeGlassPageTexture(pageNum, sectionHint, isHighlighted) {
  const canvas = document.createElement("canvas");
  canvas.width = 440;
  canvas.height = 540;
  const ctx = canvas.getContext("2d");

  ctx.fillStyle = isHighlighted ? "rgba(42, 36, 24, 0.94)" : "rgba(18, 21, 28, 0.86)";
  ctx.fillRect(0, 0, canvas.width, canvas.height);

  ctx.strokeStyle = isHighlighted ? "#C9A96E" : "rgba(201,169,110,0.28)";
  ctx.lineWidth = isHighlighted ? 10 : 4;
  ctx.strokeRect(4, 4, canvas.width - 8, canvas.height - 8);

  ctx.fillStyle = isHighlighted ? "#F4F1EA" : "#C9A96E";
  ctx.font = "700 30px ui-monospace, Menlo, monospace";
  ctx.fillText(`PAGE ${pageNum}`, 26, 54);

  ctx.fillStyle = "#D4CFC4";
  ctx.font = "500 22px system-ui, sans-serif";
  ctx.fillText((sectionHint || "Contract Clauses").slice(0, 30), 26, 94);

  for (let i = 0; i < 8; i++) {
    ctx.fillStyle = isHighlighted && i === 2 ? "#C9A96E" : "rgba(156, 163, 175, 0.2)";
    ctx.fillRect(26, 136 + i * 44, 240 + ((i * 47) % 130), 11);
  }

  const tex = new THREE.CanvasTexture(canvas);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

export function initContractVaultScene(container, callbacks = {}) {
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true });
  } catch (err) {
    // No WebGL (old phone / disabled GPU): keep the studio usable without 3D.
    console.warn("3D vault unavailable, continuing without it.", err);
    if (container) container.innerHTML = '<div style="padding:24px;color:#9ca3af;font-size:13px;">3D vault unavailable on this device. Use PDF Proof mode.</div>';
    return { setContractsAndActive() {}, highlightPage() {}, setCameraPreset() {}, resize() {} };
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0b0d11);

  const camera = new THREE.PerspectiveCamera(44, 1, 0.1, 70);
  camera.position.copy(CAMERA_PRESETS.vault.pos);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.maxPolarAngle = Math.PI / 2 - 0.04;
  controls.minDistance = 2.0;
  controls.maxDistance = 11.5;
  controls.target.copy(CAMERA_PRESETS.vault.target);

  scene.add(new THREE.AmbientLight(0xfff8eb, 1.15));
  const rimLight = new THREE.PointLight(0xc9a96e, 18, 18);
  rimLight.position.set(2.5, 4.5, 3.5);
  scene.add(rimLight);

  const grid = new THREE.GridHelper(12, 24, 0x2a251d, 0x161922);
  grid.position.y = -0.02;
  scene.add(grid);

  const radarMat = (opacity) =>
    new THREE.MeshBasicMaterial({ color: 0xc9a96e, transparent: true, opacity, side: THREE.DoubleSide });
  [1.45, 2.25, 3.05].forEach((radius, idx) => {
    const ring = new THREE.Mesh(new THREE.RingGeometry(radius - 0.02, radius, 72), radarMat(0.3 - idx * 0.07));
    ring.rotation.x = -Math.PI / 2;
    ring.position.set(0, 0.01, 0.25);
    scene.add(ring);
  });

  const scannerRing = new THREE.Mesh(
    new THREE.TorusGeometry(0.68, 0.022, 16, 72),
    new THREE.MeshBasicMaterial({ color: 0xc9a96e, transparent: true, opacity: 0.85 })
  );
  scannerRing.rotation.x = Math.PI / 2;
  scannerRing.position.set(0, 0.12, 0.35);
  scene.add(scannerRing);

  const interactiveMeshes = [];
  const monolithsGroup = new THREE.Group();
  const pageStackGroup = new THREE.Group();
  const riskShieldsGroup = new THREE.Group();
  const beaconsGroup = new THREE.Group();
  scene.add(monolithsGroup, pageStackGroup, riskShieldsGroup, beaconsGroup);

  let pageMeshes = [];
  let activePageHighlight = 1;
  let camGoal = null;
  const raycaster = new THREE.Raycaster();
  const pointer = new THREE.Vector2();
  let downPos = { x: 0, y: 0 };

  renderer.domElement.addEventListener("pointerdown", (e) => {
    downPos = { x: e.clientX, y: e.clientY };
  });

  renderer.domElement.addEventListener("pointerup", (e) => {
    if (Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y) > 6) return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -(((e.clientY - rect.top) / rect.height) * 2 - 1);
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(interactiveMeshes, false);
    if (hits.length > 0 && callbacks.onInspect) {
      callbacks.onInspect(hits[0].object.userData);
    }
  });

  function clearGroup(grp) {
    while (grp.children.length > 0) {
      const child = grp.children.pop();
      const idx = interactiveMeshes.indexOf(child);
      if (idx >= 0) interactiveMeshes.splice(idx, 1);
    }
  }

  function rebuildPageStack(chunks, highlightPageNum = 1) {
    clearGroup(pageStackGroup);
    pageMeshes = [];
    const maxPage = Math.max(1, ...((chunks || []).map((c) => c.page_number || 1)));
    const pageCount = Math.min(6, maxPage);
    const spacing = pageCount > 4 ? 0.92 : 1.08;

    for (let p = 1; p <= pageCount; p++) {
      const chunkForPage = (chunks || []).find((c) => c.page_number === p);
      const isHi = p === highlightPageNum;
      const offset = p - 1 - (pageCount - 1) / 2;
      const x = offset * spacing;
      const z = 0.42 + Math.abs(offset) * 0.12 + (isHi ? 0.18 : 0);
      const y = isHi ? 0.72 : 0.6;

      const matFront = new THREE.MeshStandardMaterial({
        map: makeGlassPageTexture(p, chunkForPage?.section_title || `Page ${p}`, isHi),
        transparent: true,
        opacity: isHi ? 0.98 : 0.86,
        roughness: 0.22,
        metalness: 0.14,
      });
      const edgeMat = new THREE.MeshStandardMaterial({ color: isHi ? 0xc9a96e : 0x2a251d });
      const sheet = new THREE.Mesh(
        new THREE.BoxGeometry(0.84, 1.08, 0.035),
        [edgeMat, edgeMat, edgeMat, edgeMat, matFront, edgeMat]
      );
      sheet.position.set(x, y, z);
      sheet.rotation.x = -0.22;
      sheet.rotation.y = -offset * 0.12;
      sheet.userData = { kind: "page", page: p, section: chunkForPage?.section_title || `Page ${p}` };
      pageStackGroup.add(sheet);
      interactiveMeshes.push(sheet);
      pageMeshes.push(sheet);
    }
  }

  function setContractsAndActive(contracts, activeDetail) {
    clearGroup(monolithsGroup);
    clearGroup(riskShieldsGroup);
    clearGroup(beaconsGroup);

    const list = (contracts || []).slice(0, 6);
    const arcRadius = 3.2;
    list.forEach((c, i) => {
      const isSel = activeDetail && activeDetail.id === c.id;
      const angle = -0.85 + (list.length > 1 ? (i / (list.length - 1)) * 1.7 : 0.85);
      const x = Math.sin(angle) * arcRadius;
      const z = -Math.cos(angle) * arcRadius + 0.55;
      const mesh = new THREE.Mesh(
        new THREE.BoxGeometry(0.92, 1.16, 0.07),
        [
          new THREE.MeshStandardMaterial({ color: 0x2a251d }),
          new THREE.MeshStandardMaterial({ color: 0x2a251d }),
          new THREE.MeshStandardMaterial({ color: 0x2a251d }),
          new THREE.MeshStandardMaterial({ color: 0x2a251d }),
          new THREE.MeshStandardMaterial({ map: makeMonolithTexture(c, isSel), roughness: 0.32 }),
          new THREE.MeshStandardMaterial({ color: 0x12151c }),
        ]
      );
      mesh.position.set(x, isSel ? 0.72 : 0.6, z);
      mesh.lookAt(0, mesh.position.y, 0.3);
      mesh.userData = { kind: "contract", contract: c };
      monolithsGroup.add(mesh);
      interactiveMeshes.push(mesh);
    });

    activePageHighlight = 1;
    rebuildPageStack(activeDetail?.chunks || [], activePageHighlight);

    const risks = (activeDetail?.risks || []).slice(0, 6);
    risks.forEach((r, i) => {
      const angle = (i / Math.max(1, risks.length)) * Math.PI * 2;
      const hex = r.severity === "high" ? 0xe11d48 : r.severity === "medium" ? 0xd97706 : 0x10b981;
      const shield = new THREE.Mesh(
        new THREE.OctahedronGeometry(0.19, 0),
        new THREE.MeshStandardMaterial({ color: hex, emissive: hex, emissiveIntensity: 0.32, roughness: 0.3 })
      );
      shield.position.set(Math.cos(angle) * 1.65, 0.52 + (i % 2) * 0.34, 0.3 + Math.sin(angle) * 1.65);
      shield.userData = { kind: "risk", risk: r, baseY: shield.position.y, phase: i };
      riskShieldsGroup.add(shield);
      interactiveMeshes.push(shield);
    });

    const obs = (activeDetail?.obligations || []).slice(0, 5);
    obs.forEach((o, i) => {
      const angle = 0.6 + i * 0.9;
      const radius = o.status === "completed" ? 3.05 : o.owner === "Us" ? 1.45 : 2.25;
      const hex = o.status === "completed" ? 0x10b981 : o.owner === "Us" ? 0xc9a96e : 0xd97706;
      const beacon = new THREE.Mesh(
        new THREE.CylinderGeometry(0.08, 0.13, 0.34, 16),
        new THREE.MeshStandardMaterial({ color: hex, emissive: hex, emissiveIntensity: 0.32 })
      );
      beacon.position.set(Math.cos(angle) * radius, 0.17, 0.25 + Math.sin(angle) * radius);
      beacon.userData = { kind: "obligation", obligation: o };
      beaconsGroup.add(beacon);
      interactiveMeshes.push(beacon);
    });
  }

  function highlightPage(pageNum, activeDetail) {
    activePageHighlight = pageNum || 1;
    rebuildPageStack(activeDetail?.chunks || [], activePageHighlight);
  }

  function setCameraPreset(name) {
    const preset = CAMERA_PRESETS[name] || CAMERA_PRESETS.vault;
    camGoal = { pos: preset.pos.clone(), target: preset.target.clone() };
  }

  function resize() {
    const w = container.clientWidth || 640;
    const h = container.clientHeight || 480;
    renderer.setSize(w, h);
    camera.aspect = w / h;
    camera.fov = camera.aspect < 0.95 ? 56 : 44;
    camera.updateProjectionMatrix();
  }
  resize();
  window.addEventListener("resize", resize);

  let clock = 0;
  function animate() {
    requestAnimationFrame(animate);
    clock += 0.016;
    if (camGoal) {
      camera.position.lerp(camGoal.pos, 0.1);
      controls.target.lerp(camGoal.target, 0.1);
      if (camera.position.distanceTo(camGoal.pos) < 0.04) camGoal = null;
    }

    const hiMesh = pageMeshes.find((m) => m.userData.page === activePageHighlight) || pageMeshes[0];
    if (hiMesh) {
      scannerRing.position.x += (hiMesh.position.x - scannerRing.position.x) * 0.12;
      scannerRing.position.z += (hiMesh.position.z - scannerRing.position.z) * 0.12;
      scannerRing.position.y = 0.08 + Math.sin(clock * 1.6) * 0.03;
    }

    riskShieldsGroup.children.forEach((s) => {
      s.rotation.y += 0.016;
      s.position.y = (s.userData.baseY || 0.5) + Math.sin(clock * 2 + (s.userData.phase || 0)) * 0.06;
    });

    controls.update();
    renderer.render(scene, camera);
  }
  animate();

  return { setContractsAndActive, highlightPage, setCameraPreset, resize };
}
