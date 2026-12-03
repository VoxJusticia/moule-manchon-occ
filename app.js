import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { toCreasedNormals } from 'three/addons/utils/BufferGeometryUtils.js';
import Module from './vendor/manifold.js';
import { parseStep } from './src/stepparse.js';
import { vertexNormals, normalize, adjacency, smoothField, toBinarySTL, parseSTL } from './src/meshutil.js';
import { repairMesh, reportText } from './src/repair.js';
import { meshToStep } from './src/stepwrite.js';
import * as Z from './src/zones.js';
import * as MC from './src/moldcore.js';

{
const $ = (id) => document.getElementById(id);
const status = (t) => { $('status').textContent = t; };
const busy = async (on, t) => { $('busy').classList.toggle('on', on); if (t) $('busy').textContent = t; await new Promise((r) => requestAnimationFrame(() => setTimeout(r, 30))); };

// ---------- scène ----------
const viewer = $('viewer');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(devicePixelRatio, 2)); renderer.localClippingEnabled = true;
viewer.prepend(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(35, 1, 1, 5000); camera.up.set(0, 0, 1);
const controls = new OrbitControls(camera, renderer.domElement);
scene.add(new THREE.HemisphereLight(0xffffff, 0x444444, 1.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.8); scene.add(sun);
const isDark = () => document.documentElement.dataset.theme === 'dark' || (document.documentElement.dataset.theme !== 'light' && matchMedia('(prefers-color-scheme: dark)').matches);
function resize() { const r = viewer.getBoundingClientRect(); renderer.setSize(r.width, r.height); camera.aspect = r.width / Math.max(1, r.height); camera.updateProjectionMatrix(); }
new ResizeObserver(resize).observe(viewer);
(function loop() { sun.position.copy(camera.position); scene.background = new THREE.Color(isDark() ? 0x0f1113 : 0xe9e7e2); renderer.render(scene, camera); requestAnimationFrame(loop); })();

const groups = { src: new THREE.Group(), core: new THREE.Group(), A: new THREE.Group(), B: new THREE.Group(), plane: new THREE.Group(), marks: new THREE.Group() };
for (const g of Object.values(groups)) scene.add(g);
document.querySelectorAll('#layers input').forEach((c) => c.addEventListener('change', () => { groups[c.dataset.l].visible = c.checked; if (c.dataset.l === 'src') groups.marks.visible = c.checked; }));

const cutAbove = new THREE.Plane(new THREE.Vector3(0, 0, 1), 0), cutBelow = new THREE.Plane(new THREE.Vector3(0, 0, -1), 0);
const matSrc = new THREE.MeshStandardMaterial({ color: 0xffffff, roughness: 0.75, clippingPlanes: [cutAbove], side: THREE.DoubleSide, vertexColors: true });
const matCut = new THREE.MeshStandardMaterial({ color: 0xd83a2a, roughness: 0.8, transparent: true, opacity: 0.45, clippingPlanes: [cutBelow] });
const matCore = new THREE.MeshStandardMaterial({ color: 0xece6da, roughness: 0.7 });
const matA = new THREE.MeshStandardMaterial({ color: 0x6f9fd8, roughness: 0.55, side: THREE.DoubleSide });
const matB = new THREE.MeshStandardMaterial({ color: 0x8fbf9a, roughness: 0.55, side: THREE.DoubleSide });
function geomFrom(P, I) { const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(Float32Array.from(P), 3)); g.setIndex(new THREE.BufferAttribute(Uint32Array.from(I), 1)); g.computeVertexNormals(); return g; }
function clear(g) { while (g.children.length) { const c = g.children.pop(); c.geometry?.dispose(); } }

// ---------- état ----------
let raw = null, src = null, srcMesh = null, srcN = null, bbox = null, G = null, info = null;
let zones = []; let active = null; let injPoint = null; let picking = null; let result = null; let thickOn = true; let lastName = 'moignon';
const P = () => {
  const o = {};
  for (const k of Object.keys(MC.DEFAULTS)) { const el = $(k); if (!el) continue; if (el.type === 'checkbox') o[k] = el.checked ? 1 : 0; else if (el.type === 'text' || el.tagName === 'SELECT') o[k] = el.value; else if (el.value !== '') o[k] = +el.value; }
  o.zCut = +$('zCut').value; const pa = $('partAngle').value; o.partAngle = pa === '' ? null : +pa; const az = $('airZ').value; o.airZ = az === '' ? null : +az;
  return o;
};

// ---------- chargement + réparation ----------
async function loadFile(f) {
  await busy(true, 'Lecture de ' + f.name + '…'); lastName = f.name.replace(/\.[^.]+$/, '');
  try {
    let pos, idx, extra = '';
    if (/\.stl$/i.test(f.name)) { const m = parseSTL(await f.arrayBuffer()); pos = m.positions; idx = m.indices; }
    else {
      const txt = new TextDecoder('latin1').decode(await f.arrayBuffer());
      const r = parseStep(txt, (m) => status('Lecture STEP : ' + m));
      if (r.unsupported > 0) { status(`${r.unsupported} faces courbes non gérées par le lecteur rapide : lecteur OpenCascade (plus lent)…`); await busy(true, 'Lecture OpenCascade… (peut prendre plusieurs minutes)'); const m = await occtRead(txt); pos = m.positions; idx = m.indices; }
      else { pos = r.positions; idx = r.indices; }
      extra = `, ${r.nFaces.toLocaleString('fr')} faces STEP`;
    }
    await busy(true, 'Réparation du maillage…');
    const rp = repairMesh(pos, idx, { tol: 1e-4, fill: true, minFrac: 0.01 });
    raw = { positions: rp.positions, indices: rp.indices };
    $('fileInfo').textContent = `${f.name}${extra} — ${(raw.indices.length / 3).toLocaleString('fr')} triangles. Réparation : ${reportText(rp.report)}.`;
    applyAxis();
    $('s1').classList.add('done'); $('s2').open = true; $('s3').open = true; $('s4').open = true; $('build').disabled = false;
    status('Réglez la hauteur de coupe, tracez les zones, puis générez.');
  } catch (e) { console.error(e); status('Lecture impossible : ' + e.message); }
  await busy(false);
}
async function occtRead(txt) {
  if (!window.occtimportjs) await new Promise((res, rej) => { const s = document.createElement('script'); s.src = './vendor/occt-import-js.js'; s.onload = res; s.onerror = rej; document.head.appendChild(s); });
  const occt = await window.occtimportjs({ locateFile: (p) => './vendor/' + p });
  const r = occt.ReadStepFile(new TextEncoder().encode(txt), { linearUnit: 'millimeter', linearDeflectionType: 'absolute_value', linearDeflection: 0.05, angularDeflection: 0.3 });
  const pos = [], idx = []; let off = 0;
  for (const m of r.meshes) { const p = m.attributes.position.array; for (const v of p) pos.push(v); for (const i of m.index.array) idx.push(i + off); off += p.length / 3; }
  return { positions: new Float32Array(pos), indices: new Uint32Array(idx) };
}
$('file').addEventListener('change', (e) => e.target.files[0] && loadFile(e.target.files[0]));
const drop = $('drop');
for (const el of [drop, viewer]) { ['dragover', 'dragenter'].forEach((t) => el.addEventListener(t, (e) => e.preventDefault())); el.addEventListener('drop', (e) => { e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) loadFile(f); }); }
$('upAxis').addEventListener('change', () => raw && applyAxis());

function applyAxis() {
  const ax = $('upAxis').value; const p = raw.positions; const q = new Float64Array(p.length);
  for (let i = 0; i < p.length; i += 3) {
    let x = p[i], y = p[i + 1], z = p[i + 2];
    if (ax === '-z') [x, y, z] = [x, -y, -z]; else if (ax === 'y') [x, y, z] = [x, -z, y]; else if (ax === '-y') [x, y, z] = [x, z, -y];
    else if (ax === 'x') [x, y, z] = [-z, y, x]; else if (ax === '-x') [x, y, z] = [z, y, -x];
    q[i] = x; q[i + 1] = y; q[i + 2] = z;
  }
  src = { positions: q, indices: raw.indices };
  const adj = adjacency(q.length / 3, raw.indices);
  srcN = vertexNormals(q, raw.indices); srcN = smoothField(srcN, 3, adj, 4, 0.6); normalize(srcN);
  G = Z.buildGraph(q, raw.indices);
  bbox = new THREE.Box3().setFromArray(q);
  groups.src.visible = true; groups.marks.visible = true; document.querySelector('[data-l=src]').checked = true;
  clear(groups.src); clear(groups.core); clear(groups.A); clear(groups.B); clear(groups.marks); result = null; $('dl').hidden = true;
  const g = geomFrom(q, raw.indices); g.setAttribute('color', new THREE.BufferAttribute(new Float32Array(q.length).fill(0.85), 3));
  srcMesh = new THREE.Mesh(g, matSrc); groups.src.add(srcMesh); groups.src.add(new THREE.Mesh(g, matCut));
  const zr = $('zCut'); zr.min = bbox.min.z; zr.max = bbox.max.z; zr.value = (bbox.min.z + (bbox.max.z - bbox.min.z) * 0.17).toFixed(1);
  zones = []; active = null; injPoint = null; picking = null; renderZones(); setCut();
  const c = bbox.getCenter(new THREE.Vector3()), s = bbox.getSize(new THREE.Vector3()).length();
  controls.target.copy(c); camera.position.copy(c).add(new THREE.Vector3(s * 1.1, -s * 1.3, s * 0.6)); camera.near = s / 100; camera.far = s * 50; camera.updateProjectionMatrix(); controls.update();
}

// ---------- coupe / plans ----------
function setCut() {
  const z = +$('zCut').value; $('zCutN').value = z.toFixed(1);
  cutAbove.constant = -z; cutBelow.constant = z;
  $('zCutLbl').textContent = `${(z - bbox.min.z).toFixed(1)} mm au-dessus du bas`;
  info = MC.sectionInfo(src.positions, src.indices, z);
  $('partAuto').textContent = `auto : ${(info ? MC.autoPartAngle(info) : 0).toFixed(1)}° (vide = auto)`;
  drawPlanes();
}
$('zCut').addEventListener('input', setCut);
$('zCutN').addEventListener('change', () => { $('zCut').value = $('zCutN').value; setCut(); });
for (const id of ['partAngle', 'partOffset', 'baseH']) $(id).addEventListener('input', () => src && drawPlanes());
function drawPlanes() {
  clear(groups.plane); if (!src || !info) return;
  const s = bbox.getSize(new THREE.Vector3()); const c = bbox.getCenter(new THREE.Vector3()); const z = +$('zCut').value;
  const R = Math.max(s.x, s.y) * 0.9;
  const cut = new THREE.Mesh(new THREE.PlaneGeometry(R * 1.6, R * 1.6), new THREE.MeshBasicMaterial({ color: 0xd83a2a, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false }));
  cut.position.set(c.x, c.y, z); groups.plane.add(cut);
  const pts = info.poly.map(([x, y]) => new THREE.Vector3(x, y, z)); pts.push(pts[0]);
  groups.plane.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: 0xd83a2a })));
  const H = +$('baseH').value; const ptsB = info.poly.map(([x, y]) => new THREE.Vector3(x, y, z - H)); ptsB.push(ptsB[0]);
  groups.plane.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(ptsB), new THREE.LineDashedMaterial({ color: 0xd83a2a, dashSize: 3, gapSize: 2 })).computeLineDistances());
  const F = MC.moldFrame(info, P());
  const h = s.z * 1.2 + H; const pl = new THREE.Mesh(new THREE.PlaneGeometry(R * 2.4, h), new THREE.MeshBasicMaterial({ color: 0x1d6fd8, transparent: true, opacity: 0.1, side: THREE.DoubleSide, depthWrite: false }));
  const o = F.bwd([0, 0, h / 2 - 10]); pl.matrixAutoUpdate = false;
  pl.matrix.makeBasis(new THREE.Vector3(F.t[0], F.t[1], 0), new THREE.Vector3(0, 0, 1), new THREE.Vector3(F.n[0], F.n[1], 0)).setPosition(o[0], o[1], o[2]);
  groups.plane.add(pl);
  const a0 = F.bwd([0, 0, z - F.zb]);
  groups.plane.add(new THREE.ArrowHelper(new THREE.Vector3(F.n[0], F.n[1], 0), new THREE.Vector3(...a0), R * 0.5, 0x1d6fd8, 6, 4));
}

// ---------- zones ----------
function zoneState(z) {
  const open = z.curves.find((c) => !c.closed);
  if (open) return open.pts.length < 3 ? 'draw' : 'drawok';
  if (!z.curves.length) return 'empty';
  return z.selected.size ? 'ok' : 'choose';
}
function recomputeRegions(z) {
  const barrier = new Uint8Array(G.nv);
  for (const c of z.curves) if (c.closed) for (const v of c.path) barrier[v] = 1;
  const r = Z.regions(G, barrier); z.barrier = barrier; z.lab = r.lab; z.sizes = r.sizes; z.dist = Z.distFrom(G, barrier); z.selected = new Set();
}
function renderZones() {
  const box = $('zones'); box.innerHTML = '';
  zones.forEach((z, i) => {
    const st = zoneState(z); const d = document.createElement('div'); d.className = 'zone' + (z === active ? ' active' : '');
    const msg = { empty: 'Cliquez « Tracer une courbe ».', draw: 'Cliquez des points sur la surface (3 minimum).', drawok: 'Continuez ou fermez la courbe.', choose: 'Cliquez sur la partie à épaissir.', ok: `${z.selected.size} partie(s) choisie(s) — recliquez pour changer.` }[st];
    d.innerHTML = `<header><span>Zone ${i + 1}</span><span class="btns"><button data-a="del">Supprimer</button></span></header>
      <div class="state"></div>
      <div class="row"><label>Épaisseur dans la zone (mm)</label><input type="number" step="0.5" data-f="thick"></div>
      <div class="row"><label>Transition hors zone (mm)<small class="fallAuto"></small></label><input type="number" step="1" data-f="falloff" placeholder="auto"></div>
      <div class="btns"></div>`;
    d.querySelector('.state').textContent = msg;
    d.querySelector('[data-f=thick]').value = z.thick; d.querySelector('[data-f=falloff]').value = z.falloff > 0 ? z.falloff : ''; d.querySelector('.fallAuto').textContent = `vide = auto, douce (${Z.autoFalloff(z.thick, +$('liner').value).toFixed(0)} mm)`;
    const btns = d.querySelectorAll('.btns')[1];
    const add = (label, fn, cls) => { const b = document.createElement('button'); b.textContent = label; if (cls) b.className = cls; b.addEventListener('click', fn); btns.appendChild(b); };
    if (st === 'draw' || st === 'drawok') { if (st === 'drawok') add('Fermer la courbe', () => closeCurve(z), 'primary'); add('Annuler le point', () => { const c = z.curves.at(-1); c.pts.pop(); c.path = c.pts.length > 1 ? Z.openPath(G, c.pts) : c.pts.slice(); refresh(); }); }
    else { add('Tracer une courbe', () => { z.curves.push({ pts: [], path: [], closed: false }); active = z; picking = 'zone'; refresh(); }); if (st === 'choose' || st === 'ok') add('Choisir la partie', () => { active = z; picking = 'region'; status('Cliquez sur la partie à épaissir.'); refresh(); }); }
    d.querySelectorAll('input').forEach((inp) => inp.addEventListener('change', () => { z[inp.dataset.f] = inp.value === '' ? 0 : +inp.value; refresh(); }));
    d.querySelector('[data-a=del]').addEventListener('click', () => { zones.splice(i, 1); if (active === z) { active = null; picking = null; } refresh(); });
    d.addEventListener('pointerdown', () => { if (active !== z) { active = z; if (zoneState(z) === 'choose' || zoneState(z) === 'ok') picking = 'region'; renderZones(); paint(); } });
    box.appendChild(d);
  });
}
function closeCurve(z) {
  const c = z.curves.at(-1); const path = Z.closedPath(G, c.pts);
  if (!path) { status('Impossible de fermer : les points ne sont pas reliés par la surface.'); return; }
  c.path = path; c.closed = true; recomputeRegions(z);
  // proposition : la plus petite des grandes parties au-dessus de la coupe
  picking = 'region'; status('Courbe fermée. Cliquez sur la partie à épaissir (elle passe en orange).'); refresh();
}
function refresh() { renderZones(); drawMarks(); paint(); }
function drawMarks() {
  clear(groups.marks); const Pp = src.positions;
  for (const z of zones) for (const c of z.curves) {
    const ids = c.closed ? [...c.path, c.path[0]] : (c.path.length ? c.path : c.pts);
    if (ids.length) {
      const pts = ids.map((v) => new THREE.Vector3(Pp[3 * v] + srcN[3 * v] * 0.4, Pp[3 * v + 1] + srcN[3 * v + 1] * 0.4, Pp[3 * v + 2] + srcN[3 * v + 2] * 0.4));
      groups.marks.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({ color: z === active ? 0xff6a2b : 0xb04a1c, depthTest: false })));
    }
    const cp = c.pts.map((v) => new THREE.Vector3(Pp[3 * v], Pp[3 * v + 1], Pp[3 * v + 2]));
    groups.marks.add(new THREE.Points(new THREE.BufferGeometry().setFromPoints(cp), new THREE.PointsMaterial({ color: 0xff6a2b, size: 7, sizeAttenuation: false, depthTest: false })));
  }
  const ip = injPoint ?? defaultInj();
  if (ip) { const sph = new THREE.Mesh(new THREE.SphereGeometry(2.2, 16, 12), new THREE.MeshBasicMaterial({ color: 0xff6a2b, depthTest: false })); sph.position.set(...ip); sph.renderOrder = 5; groups.marks.add(sph); }
}
// couleurs : parties de la zone active pendant le choix, sinon carte d'épaisseur
function thicknessField() { const done = zones.filter((z) => z.lab && z.selected.size); return Z.zoneField(G, done, +$('liner').value); }
function paint() {
  if (!srcMesh) return; const col = srcMesh.geometry.getAttribute('color'); const n = G.nv;
  const st = active ? zoneState(active) : null;
  if (active && active.lab && (picking === 'region' || st === 'choose')) {
    const pal = [[0.55, 0.7, 0.95], [0.6, 0.85, 0.65], [0.85, 0.75, 0.95], [0.95, 0.9, 0.6]];
    for (let i = 0; i < n; i++) {
      const l = active.lab[i]; let c;
      if (l < 0) c = [1, 0.42, 0.17]; else if (active.selected.has(l)) c = [1, 0.55, 0.25]; else c = pal[l % pal.length];
      col.array[3 * i] = c[0]; col.array[3 * i + 1] = c[1]; col.array[3 * i + 2] = c[2];
    }
    $('legend').classList.remove('on');
  } else if (thickOn) {
    const T = thicknessField(); const base = +$('liner').value; let mx = base; for (const v of T) mx = Math.max(mx, v);
    const stops = [[0.29, 0.48, 0.82], [0.27, 0.75, 0.54], [0.95, 0.82, 0.29], [1, 0.42, 0.17]];
    for (let i = 0; i < n; i++) {
      const s = mx > base ? (T[i] - base) / (mx - base) : 0; const f = Math.min(2.999, s * 3); const k = Math.floor(f), u = f - k;
      for (let d = 0; d < 3; d++) col.array[3 * i + d] = stops[k][d] * (1 - u) + stops[k + 1][d] * u;
    }
    $('legend').classList.add('on'); $('lgMin').textContent = base.toFixed(1) + ' mm'; $('lgMax').textContent = mx.toFixed(1) + ' mm';
  } else { col.array.fill(0.85); $('legend').classList.remove('on'); }
  col.needsUpdate = true;
}
function defaultInj() { if (!src) return null; const p = src.positions; let k = 2; for (let i = 5; i < p.length; i += 3) if (p[i] > p[k]) k = i; return [p[k - 2], p[k - 1], p[k]]; }
$('addZone').addEventListener('click', () => {
  if (!src) return; const z = { curves: [{ pts: [], path: [], closed: false }], thick: 6, falloff: 0, selected: new Set() };
  zones.push(z); active = z; picking = 'zone'; status('Cliquez des points sur la surface pour tracer la courbe.'); refresh();
});
$('showThick').addEventListener('click', () => { thickOn = !thickOn; if (thickOn) { picking = picking === 'region' ? null : picking; } paint(); });
$('liner').addEventListener('change', () => { renderZones(); paint(); });
$('pickInj').addEventListener('click', () => { if (!src) return; picking = 'inj'; status('Cliquez sur le moignon à l\'endroit du point d\'injection.'); });

const ray = new THREE.Raycaster(); let down = null;
renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 4 || !picking || !srcMesh || !groups.src.visible) return;
  const r = renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1), camera);
  const hit = ray.intersectObject(srcMesh, false).find((h) => h.point.z > +$('zCut').value); if (!hit) return;
  const Pp = src.positions; let v = hit.face.a, bd = Infinity;
  for (const k of [hit.face.a, hit.face.b, hit.face.c]) { const d = hit.point.distanceTo(new THREE.Vector3(Pp[3 * k], Pp[3 * k + 1], Pp[3 * k + 2])); if (d < bd) { bd = d; v = k; } }
  if (picking === 'zone' && active) {
    const c = active.curves.at(-1); if (c.closed) return;
    c.pts.push(v); c.path = c.pts.length > 1 ? Z.openPath(G, c.pts) : [v]; refresh();
  } else if (picking === 'region' && active && active.lab) {
    const l = active.lab[v]; if (l < 0) return;
    if (active.selected.has(l)) active.selected.delete(l); else active.selected.add(l);
    status(active.selected.size ? 'Partie choisie. Cliquez ailleurs pour en ajouter/retirer une, ou « Carte des épaisseurs » pour vérifier.' : 'Aucune partie choisie.');
    refresh();
  } else if (picking === 'inj') {
    injPoint = hit.point.toArray(); picking = null; $('injInfo').textContent = `Point d'injection : (${injPoint.map((x) => x.toFixed(1)).join(', ')})`; status('Point d\'injection placé.'); drawMarks();
  }
});
$('showThick').addEventListener('dblclick', () => {});

// ---------- génération ----------
$('build').addEventListener('click', async () => {
  await busy(true, 'Génération…');
  try {
    picking = null; await MC.initManifold(Module); // instance neuve : mémoire WASM libérée à chaque génération
    const p = P(); const t0 = performance.now();
    const field = zones.some((z) => z.selected?.size) ? thicknessField() : null;
    const res = MC.buildAll(src, p, field, [{ point: injPoint ?? defaultInj() }], (m) => status(m));
    const F = res.frame; const mtx = new THREE.Matrix4().set(F.n[0], F.t[0], 0, info.centroid[0] + p.partOffset * F.n[0], F.n[1], F.t[1], 0, info.centroid[1] + p.partOffset * F.n[1], 0, 0, 1, F.zb, 0, 0, 0, 1);
    result = { meshes: {}, stats: res.stats, frame: F };
    for (const [k, m, mat, g] of [['core', res.core, matCore, groups.core], ['A', res.halfA, matA, groups.A], ['B', res.halfB, matB, groups.B]]) {
      clear(g); const d = MC.fromManifold(m); result.meshes[k] = d;
      const mesh = new THREE.Mesh(toCreasedNormals(geomFrom(d.positions, d.indices), Math.PI / 6), mat); mesh.matrixAutoUpdate = false; mesh.matrix.copy(mtx); g.add(mesh);
    }
    explode(); groups.src.visible = false; groups.marks.visible = false; document.querySelector('[data-l=src]').checked = false;
    const s = res.stats;
    $('buildInfo').textContent = `Moule : ${(2 * s.Umax).toFixed(1)} × ${(s.Y1 - s.Y0).toFixed(1)} × ${s.Ztop.toFixed(1)} mm · ${s.bolts} vis (${p.boltMode === "nombre" ? "nombre imposé" : "pas " + p.boltPitch + " mm"}) · silicone ≈ ${(s.silicone / 1000).toFixed(0)} cm³${p.airOn ? ` · trous d'air à ${s.airZ.toFixed(0)} mm` : ''} · ${((performance.now() - t0) / 1000).toFixed(1)} s.${s.warn.length ? ' Attention : ' + s.warn.join(' ; ') + '.' : ''} Repère d'export : plan de joint en X = 0, fond en Z = 0.`;
    $('airAuto').textContent = `vide = milieu de la cavité (${((p.baseH + s.cavTop) / 2).toFixed(0)} mm)`;
    $('dl').hidden = false; ['s2', 's3', 's4'].forEach((id) => $(id).classList.add('done'));
    status('Moule généré. Vérifiez puis téléchargez.');
  } catch (e) { console.error(e); status('Erreur : ' + (e.message || e)); }
  await busy(false);
});
function explode() { if (!result) return; const e = +$('explode').value; const n = result.frame.n; groups.A.position.set(n[0] * e, n[1] * e, 0); groups.B.position.set(-n[0] * e, -n[1] * e, 0); }
$('explode').addEventListener('input', explode);

// ---------- téléchargements (ZIP compressé) ----------
let dlCap = null; (async () => { try { if (window.claude?.use) dlCap = await window.claude.use('downloads'); } catch { dlCap = null; } })();
const CRC = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
const crc32 = (u) => { let c = 0xffffffff; for (let i = 0; i < u.length; i++) c = CRC[(c ^ u[i]) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; };
async function deflate(u) { if (typeof CompressionStream === 'undefined') return null; const s = new Blob([u]).stream().pipeThrough(new CompressionStream('deflate-raw')); return new Uint8Array(await new Response(s).arrayBuffer()); }
async function zip(files) {
  const parts = [], central = []; let off = 0;
  for (const f of files) {
    const name = new TextEncoder().encode(f.name), d = f.data, crc = crc32(d); const z = await deflate(d); const body = z || d; const method = z ? 8 : 0;
    const h = new DataView(new ArrayBuffer(30)); h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(8, method, true); h.setUint32(14, crc, true); h.setUint32(18, body.length, true); h.setUint32(22, d.length, true); h.setUint16(26, name.length, true);
    parts.push(new Uint8Array(h.buffer), name, body);
    const c = new DataView(new ArrayBuffer(46)); c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(10, method, true); c.setUint32(16, crc, true); c.setUint32(20, body.length, true); c.setUint32(24, d.length, true); c.setUint16(28, name.length, true); c.setUint32(42, off, true);
    central.push(new Uint8Array(c.buffer), name); off += 30 + name.length + body.length;
  }
  const csize = central.reduce((s, u) => s + u.length, 0);
  const e = new DataView(new ArrayBuffer(22)); e.setUint32(0, 0x06054b50, true); e.setUint16(8, files.length, true); e.setUint16(10, files.length, true); e.setUint32(12, csize, true); e.setUint32(16, off, true);
  return new Blob([...parts, ...central, new Uint8Array(e.buffer)], { type: 'application/zip' });
}
const names = { core: 'moule_moignon', A: 'moule_final_A', B: 'moule_final_B' };
let cache = {};
document.querySelectorAll('#dl button').forEach((b) => b.addEventListener('click', async () => {
  if (!result) return; const fmt = b.dataset.k; const filename = `${lastName}_moule_${fmt}.zip`;
  try {
    if (!cache[fmt] || cache[fmt].result !== result) {
      await busy(true, fmt === 'step' ? 'Écriture des STEP…' : 'Écriture des STL…');
      const files = [];
      for (const k of ['core', 'A', 'B']) {
        const m = result.meshes[k];
        if (fmt === 'step') { status(`STEP : ${names[k]}…`); await new Promise((r) => setTimeout(r, 20)); files.push({ name: names[k] + '.step', data: new TextEncoder().encode(meshToStep(m.positions, m.indices, names[k]).text) }); }
        else files.push({ name: names[k] + '.stl', data: toBinarySTL(m.positions, m.indices) });
      }
      status('Compression…'); cache[fmt] = { result, blob: await zip(files) }; await busy(false);
      status('Fichier prêt : cliquez à nouveau pour l\'enregistrer.'); b.textContent = b.textContent.replace('Télécharger', 'Enregistrer');
      return; // la sauvegarde doit partir d'un clic de l'utilisateur
    }
    if (dlCap) await dlCap.save({ filename, data: cache[fmt].blob });
    else { const a = document.createElement('a'); a.href = URL.createObjectURL(cache[fmt].blob); a.download = filename; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 8000); }
    status(filename + ' enregistré.');
  } catch (e) { await busy(false); status(e?.code === 'declined' ? 'Téléchargement annulé.' : 'Téléchargement impossible ici : ' + (e.message || e.code || e)); }
}));
const syncBolt = () => { const pas = $('boltMode').value === 'pas'; $('boltPitch').closest('.row').hidden = !pas; $('boltN').closest('.row').hidden = pas; };
$('boltMode').addEventListener('change', syncBolt); syncBolt();
resize();
}
