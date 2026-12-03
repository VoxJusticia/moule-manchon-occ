// Génération du moule moignon (noyau) et du moule final (2 demi-moules) — Manifold WASM
import { vertexNormals, normalize, adjacency, smoothField } from './meshutil.js';
import { repairMesh, boundaryLoops, weldTol, reportText } from './repair.js';

export const DEFAULTS = {
  zCut: null,            // hauteur de coupe (repère de travail, mm)
  baseH: 30,             // hauteur du support sous la coupe
  ergAngles: '-16, 142, -102', ergW: 20, ergDepth: 4.5, ergH: 20, ergZ: 5, // ergots (angles repère moule, 0° = +X côté demi-moule A)
  ergClear: 0.5,         // jeu ergot / poche (par face)
  baseClear: 0.3,        // jeu support / logement (par face)
  drainOn: 1, drainD: 19.35, drainDepth: 5, drainAngle: 75, // rainure de drain sur le support
  liner: 3,              // épaisseur silicone de base
  shell: 3,              // épaisseur coque du moule
  normalSmooth: 12,      // itérations lissage des normales
  partAngle: null,       // angle (°) de la normale au plan de joint, null = auto
  partOffset: 0,         // décalage du plan de joint (mm)
  plateT: 3,             // épaisseur plaque de joint (par demi-moule)
  frameWall: 3, frameLip: 10, frameGap: 2, sideMargin: 18, topMargin: 20, bottomT: 5,
  boltD: 5, boltMode: 'pas', boltPitch: 25, boltN: 12, boltOffset: 6.5, frameFillet: 2, pinOn: 1, pinD: 3.4, pinInset: 4,
  tubeID: 6.1, tubeOD: 8.5, tubeExt: 15, tubeFree: 15, tubeSupport: 1, // tube d'injection
  airOn: 0, airZ: null, airD: 4, // trous d'air (mise sous pression), un par demi-moule
};

let W = null; // module manifold
export async function initManifold(Module, opts = {}) { W = await Module(opts); W.setup(); return W; }

// ---------- découpe z >= zc (surface ouverte) avec traçabilité des sommets ----------
export function clipAbove(P, I, zc) {
  const nv = P.length / 3; const out = []; const tris = []; const oa = [], ob = [], ot = [];
  const vmap = new Int32Array(nv).fill(-1); const emap = new Map();
  const zv = (i) => { const z = P[3 * i + 2]; return Math.abs(z - zc) < 1e-6 ? zc + 2e-6 : z; };
  const keep = (i) => { if (vmap[i] < 0) { vmap[i] = out.length / 3; out.push(P[3 * i], P[3 * i + 1], zv(i)); oa.push(i); ob.push(i); ot.push(0); } return vmap[i]; };
  const cut = (a, b) => {
    const k = a < b ? a * nv + b : b * nv + a; let r = emap.get(k);
    if (r !== undefined) return r;
    const za = zv(a), zb = zv(b); const t = (zc - za) / (zb - za);
    r = out.length / 3; out.push(P[3 * a] + t * (P[3 * b] - P[3 * a]), P[3 * a + 1] + t * (P[3 * b + 1] - P[3 * a + 1]), zc);
    oa.push(a); ob.push(b); ot.push(t); emap.set(k, r); return r;
  };
  for (let t = 0; t < I.length; t += 3) {
    const v = [I[t], I[t + 1], I[t + 2]]; const up = v.map((i) => zv(i) > zc); const n = up[0] + up[1] + up[2];
    if (n === 0) continue;
    if (n === 3) { tris.push(keep(v[0]), keep(v[1]), keep(v[2])); continue; }
    let r = 0; if (n === 1) { while (!up[r]) r++; } else { while (up[r]) r++; }
    const a = v[r], b = v[(r + 1) % 3], c = v[(r + 2) % 3];
    if (n === 1) { const ab = cut(a, b), ac = cut(a, c); tris.push(keep(a), ab, ac); }
    else { const ab = cut(a, b), ac = cut(a, c); const B = keep(b), C = keep(c); tris.push(ab, B, C, ab, C, ac); }
  }
  return { positions: new Float64Array(out), indices: new Uint32Array(tris), origin: { a: oa, b: ob, t: ot } };
}
const transfer = (field, org) => { const n = org.a.length; const f = new Float64Array(n); for (let i = 0; i < n; i++) f[i] = field[org.a[i]] * (1 - org.t[i]) + field[org.b[i]] * org.t[i]; return f; };

// bouchon plan (z = const) des boucles de bord : triangulation robuste de Manifold, normale vers -z
function capLoops(P, I) {
  const { loops } = boundaryLoops(I); if (!loops.length) return [];
  const polys = loops.map((l) => l.map((i) => [P[3 * i], P[3 * i + 1]])); const flat = loops.flat();
  let tris;
  try { tris = W.triangulate(polys, 1e-7); } catch (e) { tris = []; }
  const add = [];
  for (const [i, j, k] of tris) {
    const a = flat[i], b = flat[j], c = flat[k];
    const cz = (P[3 * b] - P[3 * a]) * (P[3 * c + 1] - P[3 * a + 1]) - (P[3 * b + 1] - P[3 * a + 1]) * (P[3 * c] - P[3 * a]);
    if (cz < 0) add.push(a, b, c); else add.push(a, c, b);
  }
  return add;
}

export function toManifold(P, I) {
  const mesh = new W.Mesh({ numProp: 3, vertProperties: Float32Array.from(P), triVerts: Uint32Array.from(I) });
  mesh.merge();
  return new W.Manifold(mesh);
}
// construction robuste : essai direct, sinon réparation puis nouvel essai
function solid(P, I, label, log) {
  try { return toManifold(P, I); } catch (e) {
    const r = repairMesh(P, I, { tol: 1e-4, fill: true, minFrac: 0.02 });
    log?.(`${label} : réparation (${reportText(r.report)})`);
    try { return toManifold(r.positions, r.indices); } catch (e2) {
      const r2 = repairMesh(r.positions, r.indices, { tol: 1e-3, fill: true, minFrac: 0.05 });
      try { return toManifold(r2.positions, r2.indices); } catch (e3) { throw new Error(`${label} : maillage non réparable (${e3.message})`); }
    }
  }
}
export function fromManifold(m) {
  const mesh = m.getMesh(); const np = mesh.numProp; const nv = mesh.vertProperties.length / np;
  const P = new Float32Array(nv * 3); for (let i = 0; i < nv; i++) { P[3 * i] = mesh.vertProperties[np * i]; P[3 * i + 1] = mesh.vertProperties[np * i + 1]; P[3 * i + 2] = mesh.vertProperties[np * i + 2]; }
  const w = weldTol(P, mesh.triVerts, 1e-6); const T = [];
  for (let t = 0; t < w.I.length; t += 3) { const a = w.I[t], b = w.I[t + 1], c = w.I[t + 2]; if (a !== b && b !== c && a !== c) T.push(a, b, c); }
  return splitNonManifold(Float32Array.from(w.P), Uint32Array.from(T));
}
// sépare les arêtes partagées par 4 faces (contact arête/arête) en dupliquant les sommets par « éventail »
export function splitNonManifold(P, I) {
  const nt = I.length / 3; const nv = P.length / 3;
  // éventails autour de chaque sommet : faces reliées par une arête manifold (2 faces)
  const ek = (a, b) => (a < b ? a * 4294967296 + b : b * 4294967296 + a);
  const ef = new Map(); for (let t = 0; t < nt; t++) for (let k = 0; k < 3; k++) { const kk = ek(I[3 * t + k], I[3 * t + (k + 1) % 3]); const l = ef.get(kk); if (l) l.push(t); else ef.set(kk, [t]); }
  let bad = false; for (const l of ef.values()) if (l.length !== 2) { bad = true; break; }
  if (!bad) return { positions: P, indices: I };
  const vf = Array.from({ length: nv }, () => []); for (let t = 0; t < nt; t++) for (let k = 0; k < 3; k++) vf[I[3 * t + k]].push(t);
  const J = Uint32Array.from(I); const Pl = Array.from(P);
  for (let v = 0; v < nv; v++) {
    const faces = vf[v]; if (faces.length < 2) continue;
    const comp = new Map(); let nc = 0;
    for (const f of faces) {
      if (comp.has(f)) continue; const st = [f]; comp.set(f, nc);
      while (st.length) {
        const t = st.pop();
        for (let k = 0; k < 3; k++) { const a = I[3 * t + k], b = I[3 * t + (k + 1) % 3]; if (a !== v && b !== v) continue; const l = ef.get(ek(a, b)); if (l.length !== 2) continue; const u = l[0] === t ? l[1] : l[0]; if (!comp.has(u)) { comp.set(u, nc); st.push(u); } }
      }
      nc++;
    }
    if (nc < 2) continue;
    for (let c = 1; c < nc; c++) { const nid = Pl.length / 3; Pl.push(P[3 * v], P[3 * v + 1], P[3 * v + 2]); for (const [f, cc] of comp) if (cc === c) for (let k = 0; k < 3; k++) if (I[3 * f + k] === v) J[3 * f + k] = nid; }
  }
  return { positions: Float32Array.from(Pl), indices: J };
}

// ---------- analyse : section à zc ----------
function signedArea2(P, l) { let s = 0; for (let k = 0; k < l.length; k++) { const i = l[k], j = l[(k + 1) % l.length]; s += P[3 * i] * P[3 * j + 1] - P[3 * j] * P[3 * i + 1]; } return s / 2; }
export function sectionInfo(P, I, zc) {
  const cl = clipAbove(P, I, zc); const { loops } = boundaryLoops(cl.indices);
  let best = null, bestA = 0;
  for (const l of loops) { const a = Math.abs(signedArea2(cl.positions, l)); if (a > bestA) { bestA = a; best = l; } }
  if (!best) return null;
  const poly = best.map((i) => [cl.positions[3 * i], cl.positions[3 * i + 1]]);
  let cx = 0, cy = 0, A = 0;
  for (let k = 0; k < poly.length; k++) { const [x0, y0] = poly[k], [x1, y1] = poly[(k + 1) % poly.length]; const c = x0 * y1 - x1 * y0; A += c; cx += (x0 + x1) * c; cy += (y0 + y1) * c; }
  A /= 2; cx /= 6 * A; cy /= 6 * A; if (A < 0) poly.reverse();
  let tx = 0, ty = 0, n = 0, zmax = -Infinity;
  for (let i = 0; i < P.length; i += 3) if (P[i + 2] > zc) { tx += P[i]; ty += P[i + 1]; n++; zmax = Math.max(zmax, P[i + 2]); }
  tx /= n || 1; ty /= n || 1;
  return { poly, centroid: [cx, cy], area: Math.abs(A), lean: [tx - cx, ty - cy], zmax, nLoops: loops.length };
}
export function autoPartAngle(info) { const [lx, ly] = info.lean; if (Math.hypot(lx, ly) < 2) return 0; return (Math.atan2(ly, lx) * 180) / Math.PI + 90; }

export function moldFrame(info, p) {
  const th = ((p.partAngle ?? autoPartAngle(info)) * Math.PI) / 180;
  const n = [Math.cos(th), Math.sin(th)], t = [-Math.sin(th), Math.cos(th)];
  const c = info.centroid; const zb = p.zCut - p.baseH;
  const fwd = (q) => { const dx = q[0] - c[0], dy = q[1] - c[1]; return [dx * n[0] + dy * n[1] - p.partOffset, dx * t[0] + dy * t[1], q[2] - zb]; };
  const bwd = (q) => { const u = q[0] + p.partOffset, v = q[1]; return [c[0] + u * n[0] + v * t[0], c[1] + u * n[1] + v * t[1], q[2] + zb]; };
  const rotVec = (v) => [v[0] * n[0] + v[1] * n[1], v[0] * t[0] + v[1] * t[1], v[2]];
  return { fwd, bwd, rotVec, th, n, t, zb };
}
function transformArr(P, f) { const o = new Float64Array(P.length); for (let i = 0; i < P.length; i += 3) { const q = f([P[i], P[i + 1], P[i + 2]]); o[i] = q[0]; o[i + 1] = q[1]; o[i + 2] = q[2]; } return o; }
export const parseAngles = (s) => String(s ?? '').split(/[;,\s]+/).map((x) => x.replace('−', '-')).filter((x) => x !== '' && !isNaN(+x)).map(Number);

// ---------- surface du moignon au-dessus de la coupe, normales lissées, bouchon ----------
function stumpSurface(PM, I, H, p, field, log) {
  const margin = p.surfMargin ?? 4; const zLow = H - margin;
  const cl = clipAbove(PM, I, zLow);
  const nv = cl.positions.length / 3;
  const adj = adjacency(nv, cl.indices);
  let N = vertexNormals(cl.positions, cl.indices); N = smoothField(N, 3, adj, p.normalSmooth, 0.6); normalize(N);
  const onB = new Uint8Array(nv); for (let i = 0; i < nv; i++) if (Math.abs(cl.positions[3 * i + 2] - zLow) < 1e-9) onB[i] = 1;
  for (let i = 0; i < nv; i++) if (onB[i]) { N[3 * i + 2] = 0; const l = Math.hypot(N[3 * i], N[3 * i + 1]) || 1; N[3 * i] /= l; N[3 * i + 1] /= l; }
  // bouchon calculé sur la géométrie NON déplacée (topologie stable)
  const cap = capLoops(cl.positions, cl.indices);
  const raw = transfer(field, cl.origin); const sm = smoothField(raw, 1, adj, 3, 0.5); const T = raw.map((v, i) => Math.max(v, sm[i])); // jamais moins épais que demandé
  return { positions: cl.positions, indices: cl.indices, cap, normals: N, onB, zLow, T, adj };
}
function offsetSolid(S, d, label, log) {
  const nv = S.positions.length / 3; const Q = new Float64Array(S.positions.length);
  for (let i = 0; i < nv; i++) { for (let k = 0; k < 3; k++) Q[3 * i + k] = S.positions[3 * i + k] + S.normals[3 * i + k] * d[i]; if (S.onB[i]) Q[3 * i + 2] = S.zLow; }
  const I = new Uint32Array(S.indices.length + S.cap.length); I.set(S.indices); I.set(S.cap, S.indices.length);
  return solid(Q, I, label, log);
}

// ---------- ergots / drain ----------
function rayHit(poly, ang, o = [0, 0]) {
  const dir = [Math.cos(ang), Math.sin(ang)]; let best = null;
  for (let i = 0; i < poly.length; i++) {
    const A = poly[i], B = poly[(i + 1) % poly.length]; const ex = B[0] - A[0], ey = B[1] - A[1]; const den = dir[0] * ey - dir[1] * ex; if (Math.abs(den) < 1e-12) continue;
    const s = ((A[0] - o[0]) * ey - (A[1] - o[1]) * ex) / den; const u = ((A[0] - o[0]) * dir[1] - (A[1] - o[1]) * dir[0]) / den;
    if (s > 0 && u >= 0 && u <= 1 && (!best || s > best.s)) best = { s, pt: [o[0] + s * dir[0], o[1] + s * dir[1]] };
  }
  if (!best) return null;
  let nx = 0, ny = 0;
  for (let i = 0; i < poly.length; i++) { const A = poly[i], B = poly[(i + 1) % poly.length]; if (Math.hypot((A[0] + B[0]) / 2 - best.pt[0], (A[1] + B[1]) / 2 - best.pt[1]) > 8) continue; nx += B[1] - A[1]; ny += -(B[0] - A[0]); }
  const ln = Math.hypot(nx, ny) || 1; nx /= ln; ny /= ln; if (nx * dir[0] + ny * dir[1] < 0) { nx = -nx; ny = -ny; }
  return { pt: best.pt, n: [nx, ny] };
}
function ergotBoxes(polyM, p, grow, o) {
  const boxes = [];
  for (const deg of parseAngles(p.ergAngles)) {
    const h = rayHit(polyM, (deg * Math.PI) / 180, o); if (!h) continue;
    const inward = 3; const w = p.ergW + 2 * grow, depth = p.ergDepth + grow + inward, hh = p.ergH + 2 * grow;
    const b = W.Manifold.cube([depth, w, hh], false).translate([-inward, -w / 2, 0]).rotate([0, 0, (Math.atan2(h.n[1], h.n[0]) * 180) / Math.PI]).translate([h.pt[0], h.pt[1], p.ergZ - grow]);
    boxes.push({ m: b, pt: h.pt, n: h.n });
  }
  return boxes;
}

// ---------- construction complète ----------
/** src: {positions, indices} réparé ; field: épaisseur silicone totale par sommet de src (ou null = p.liner) ; tubes: [{point}] */
export function buildAll(src, p, field, tubes, log = () => {}) {
  p = { ...DEFAULTS, ...p };
  const P = src.positions, I = src.indices; const warn = [];
  log('Section de coupe…');
  const info = sectionInfo(P, I, p.zCut); if (!info) throw new Error('Aucune section à cette hauteur de coupe');
  const F = moldFrame(info, p); const H = p.baseH;
  const PM = transformArr(P, F.fwd);
  const fieldAll = field ? Float64Array.from(field) : new Float64Array(P.length / 3).fill(p.liner);
  // ---- noyau
  log('Noyau : coupe + réparation…');
  const top = clipAbove(PM, I, H);
  const topM = solid(top.positions, new Uint32Array([...top.indices, ...capLoops(top.positions, top.indices)]), 'Noyau (partie haute)', log);
  const polyM = info.poly.map(([x, y]) => { const q = F.fwd([x, y, 0]); return [q[0], q[1]]; });
  const o = [-p.partOffset, 0];
  const sec = new W.CrossSection([polyM], 'EvenOdd');
  const base = sec.extrude(H + 0.02).translate([0, 0, -0.01]);
  const ergs = ergotBoxes(polyM, p, 0, o);
  let core = W.Manifold.union([topM, base, ...ergs.map((e) => e.m)]).trimByPlane([0, 0, 1], 0);
  if (p.drainOn) {
    const h = rayHit(polyM, (p.drainAngle * Math.PI) / 180, o);
    if (h) {
      const r = p.drainD / 2; const c = [h.pt[0] + h.n[0] * (r - p.drainDepth), h.pt[1] + h.n[1] * (r - p.drainDepth)];
      core = core.subtract(W.Manifold.cylinder(H + 2, r, r, 96).translate([c[0], c[1], -1]));
      for (const e of ergs) if (Math.hypot(e.pt[0] - h.pt[0], e.pt[1] - h.pt[1]) < r + p.ergW / 2) warn.push('le drain touche un ergot');
    }
  }
  // ---- surface, épaisseurs, cavité et coque
  log('Surface du moignon et normales…');
  const S = stumpSurface(PM, I, H, p, fieldAll, log);
  log('Cavité (épaisseur silicone)…');
  const cav = offsetSolid(S, S.T, 'Cavité', log).trimByPlane([0, 0, 1], H);
  log('Coque extérieure…');
  const outer = offsetSolid(S, S.T.map((v) => v + p.shell), 'Coque', log).trimByPlane([0, 0, 1], H - 0.01);
  // ---- logement du support + anneau + poches
  log('Logement du support et poches d\'ergots…');
  const opening = sec.offset(p.baseClear, 'Round').extrude(H + 2).translate([0, 0, -1]);
  const pocketsRaw = ergotBoxes(polyM, p, p.ergClear, o); const L = 400; const pockets = [];
  for (const e of pocketsRaw) {
    pockets.push(W.Manifold.hull([e.m, e.m.translate([-L, 0, 0])]).trimByPlane([1, 0, 0], 0));
    pockets.push(W.Manifold.hull([e.m, e.m.translate([L, 0, 0])]).trimByPlane([-1, 0, 0], 0));
  }
  const ergFoot = pocketsRaw.map((e) => e.m.slice(p.ergZ + p.ergH / 2));
  const ring = W.CrossSection.union([sec.offset(p.baseClear, 'Round'), ...ergFoot]).offset(p.shell, 'Round').extrude(H + 0.3);
  // ---- cadre
  const solidOuter = W.Manifold.union([outer, ring]);
  const bb = solidOuter.boundingBox();
  const Umax = Math.max(Math.abs(bb.min[0]), Math.abs(bb.max[0])) + p.frameGap;
  // contour des vis (décalé de la coque dans le plan de joint) : le cadre s'élargit pour que les vis restent hors des retours
  const outline = solidOuter.rotate([0, -90, 0]).slice(0); // (x' = -z, y)
  const off = outline.offset(p.boltOffset + p.boltD / 2, 'Round').toPolygons();
  const r = p.boltD / 2 + 1.5;
  let pyMin = Infinity, pyMax = -Infinity; for (const poly of off) for (const [, y] of poly) { pyMin = Math.min(pyMin, y); pyMax = Math.max(pyMax, y); }
  const Y0 = Math.min(bb.min[1] - p.sideMargin, pyMin - r - p.frameLip), Y1 = Math.max(bb.max[1] + p.sideMargin, pyMax + r + p.frameLip); const Ztop = bb.max[2] + p.topMargin;
  const box = (x0, x1, y0, y1, z0, z1) => W.Manifold.cube([x1 - x0, y1 - y0, z1 - z0], false).translate([x0, y0, z0]);
  // plaque de joint + cadre en C : profil 2D (x, y) extrudé en z, congés de raccordement dans les angles rentrants
  const rect = (x0, x1, y0, y1) => W.CrossSection.square([x1 - x0, y1 - y0], false).translate([x0, y0]);
  const prof = [rect(-p.plateT, p.plateT, Y0, Y1)];
  for (const s of [-1, 1]) {
    const yw0 = s > 0 ? Y1 - p.frameWall : Y0, yl0 = s > 0 ? Y1 - p.frameLip : Y0;
    prof.push(rect(-Umax, Umax, yw0, yw0 + p.frameWall));
    for (const u of [-1, 1]) prof.push(rect(u > 0 ? Umax - p.frameWall : -Umax, u > 0 ? Umax : -Umax + p.frameWall, yl0, yl0 + p.frameLip));
  }
  let frame2D = W.CrossSection.union(prof);
  if (p.frameFillet > 0) frame2D = frame2D.offset(p.frameFillet, 'Round').offset(-p.frameFillet, 'Round');
  const parts = [solidOuter, frame2D.extrude(Ztop), box(-Umax, Umax, Y0, Y1, 0, p.bottomT)];
  // ---- tubes d'injection (+ renfort à 45° sauf sur les derniers mm)
  const holes = [];
  for (const tb of tubes || []) {
    if (!tb.point) continue;
    const q = F.fwd(tb.point); const s = q[0] >= 0 ? 1 : -1;
    const xEnd = s * (Umax + p.tubeExt); const len = Math.abs(xEnd - q[0]);
    const cyl = (r, x0, l) => W.Manifold.cylinder(l, r, r, 48).rotate([0, 90, 0]).translate([x0, q[1], q[2]]);
    parts.push(cyl(p.tubeOD / 2, Math.min(q[0], xEnd), len));
    holes.push(cyl(p.tubeID / 2, Math.min(q[0], xEnd) - 1, len + 2));
    if (p.tubeSupport) {
      const xg = xEnd - s * p.tubeFree; const run = (xg - q[0]) * s;
      if (run > 1) {
        const w = p.tubeOD; const zt = q[2];
        const tri = new W.CrossSection([[[q[0], zt], [xg, zt], [q[0], zt - run]]], 'EvenOdd');
        parts.push(tri.extrude(w).rotate([90, 0, 0]).translate([0, q[1] + w / 2, 0]));
      }
    }
  }
  log('Union du moule…');
  let mold = W.Manifold.union(parts);
  // ---- trous de vis (nombre fixé, répartis sur la ligne décalée de la coque)
  log('Trous d\'assemblage…');
  const valid = (y, z) => z > p.bottomT + r && z < Ztop - r && y >= Y0 + p.frameLip + r - 1e-6 && y <= Y1 - p.frameLip - r + 1e-6;
  const samples = []; // points valides le long du contour, avec abscisse curviligne
  for (const poly of off) {
    for (let i = 0; i < poly.length; i++) {
      const A = poly[i], B = poly[(i + 1) % poly.length]; const seg = Math.hypot(B[0] - A[0], B[1] - A[1]); const n = Math.max(1, Math.ceil(seg / 0.5));
      for (let k = 0; k < n; k++) { const t = k / n; const y = A[1] + t * (B[1] - A[1]), z = -(A[0] + t * (B[0] - A[0])); if (valid(y, z)) samples.push([y, z, seg / n]); }
    }
  }
  const total = samples.reduce((s, x) => s + x[2], 0); const bolts = [];
  if (globalThis.__DBG) console.log("contour", off.map((q) => q.length), "longueur valide", total.toFixed(0), "Y0..Y1", Y0.toFixed(0), Y1.toFixed(0), "Ztop", Ztop.toFixed(0));
  const nB = p.boltMode === 'nombre' ? Math.round(p.boltN) : (p.boltPitch > 0 ? Math.max(1, Math.round(total / p.boltPitch)) : 0);
  if (nB > 0 && total > 0) {
    const step = total / nB; let acc = 0, nextAt = step / 2;
    for (const [y, z, dl] of samples) { acc += dl; if (acc >= nextAt && bolts.length < nB) { bolts.push([y, z]); nextAt += step; } }
  }
  // perçage limité à la plaque de joint (ne touche ni la coque ni le cadre)
  for (const [y, z] of bolts) holes.push(W.Manifold.cylinder(2 * p.plateT + 2, p.boltD / 2, p.boltD / 2, 32).rotate([0, 90, 0]).translate([-p.plateT - 1, y, z]));
  if (p.pinOn) for (const sy of [-1, 1]) for (const sz of [0, 1]) {
    const iy = p.frameLip + p.pinD / 2 + 1.5; const y = sy > 0 ? Y1 - iy : Y0 + iy, z = sz ? Ztop - p.pinInset - p.pinD / 2 : p.bottomT + p.frameFillet + p.pinD / 2 + 1;
    holes.push(W.Manifold.cylinder(2 * p.plateT + 2, p.pinD / 2, p.pinD / 2, 24).rotate([0, 90, 0]).translate([-p.plateT - 1, y, z]));
  }
  // ---- trous d'air (un par demi-moule, perpendiculaires au plan de joint)
  if (p.airOn) {
    const cb = cav.boundingBox(); const az = p.airZ ?? (H + cb.max[2]) / 2; p.airZUsed = az;
    const cs = cav.slice(az); const bx = cs.bounds();
    if (cs.area() > 1) {
      const yc = (bx.min[1] + bx.max[1]) / 2;
      holes.push(W.Manifold.cylinder(4 * Umax + 2 * p.tubeExt, p.airD / 2, p.airD / 2, 32).rotate([0, 90, 0]).translate([-2 * Umax - p.tubeExt, yc, az]));
    } else warn.push(`trou d'air : pas de cavité à ${az.toFixed(0)} mm`);
  }
  log('Soustraction cavité / logement / trous…');
  mold = W.Manifold.difference([mold, cav, opening, ...pockets, ...holes]);
  log('Séparation des deux demi-moules…');
  const A = mold.trimByPlane([1, 0, 0], 0), B = mold.trimByPlane([-1, 0, 0], 0);
  const stats = { Umax, Y0, Y1, Ztop, bolts: bolts.length, info, warn, airZ: p.airZUsed, cavTop: cav.boundingBox().max[2], silicone: cav.subtract(core).volume() };
  return { core, halfA: A, halfB: B, cavity: cav, stats, frame: F };
}
