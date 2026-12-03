// Réparation de maillage : soudure, triangles dégénérés/doublons, arêtes non-manifold,
// petites îles, orientation cohérente, bouchage des trous.
import { earcut } from './stepparse.js';

const key = (a, b) => (a < b ? a * 4294967296 + b : b * 4294967296 + a);

export function weldTol(P, I, tol) {
  const inv = 1 / tol; const map = new Map(); const nv = P.length / 3;
  const remap = new Uint32Array(nv); const out = [];
  for (let i = 0; i < nv; i++) {
    const k = Math.round(P[3 * i] * inv) + '_' + Math.round(P[3 * i + 1] * inv) + '_' + Math.round(P[3 * i + 2] * inv);
    let r = map.get(k); if (r === undefined) { r = out.length / 3; map.set(k, r); out.push(P[3 * i], P[3 * i + 1], P[3 * i + 2]); }
    remap[i] = r;
  }
  const J = new Uint32Array(I.length); for (let k = 0; k < I.length; k++) J[k] = remap[I[k]];
  return { P: new Float64Array(out), I: J };
}
function triArea2(P, a, b, c) {
  const ux = P[3 * b] - P[3 * a], uy = P[3 * b + 1] - P[3 * a + 1], uz = P[3 * b + 2] - P[3 * a + 2];
  const vx = P[3 * c] - P[3 * a], vy = P[3 * c + 1] - P[3 * a + 1], vz = P[3 * c + 2] - P[3 * a + 2];
  return Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx);
}
export function edgeFaces(I) {
  const m = new Map();
  for (let t = 0; t < I.length / 3; t++) for (let k = 0; k < 3; k++) {
    const a = I[3 * t + k], b = I[3 * t + (k + 1) % 3]; const kk = key(a, b);
    let l = m.get(kk); if (!l) { l = []; m.set(kk, l); } l.push(t);
  }
  return m;
}
// boucles de bord orientées (sens des triangles)
export function boundaryLoops(I) {
  const ef = edgeFaces(I); const next = new Map(); let multi = false;
  for (let t = 0; t < I.length / 3; t++) for (let k = 0; k < 3; k++) {
    const a = I[3 * t + k], b = I[3 * t + (k + 1) % 3];
    if (ef.get(key(a, b)).length === 1) { if (next.has(a)) { multi = true; next.get(a).push(b); } else next.set(a, [b]); }
  }
  const loops = []; const used = new Set();
  for (const [s, outs] of next) for (const first of outs) {
    const ek = s + '>' + first; if (used.has(ek)) continue;
    const loop = [s]; let prev = s, cur = first; used.add(ek); let guard = 0;
    while (cur !== s && guard++ < 1e7) {
      loop.push(cur); const cand = (next.get(cur) || []).filter((n) => !used.has(cur + '>' + n));
      if (!cand.length) break; const n = cand[0]; used.add(cur + '>' + n); prev = cur; cur = n;
    }
    if (cur === s && loop.length >= 3) loops.push(loop);
  }
  return { loops, multi };
}
// triangule une boucle (projection sur le plan de Newell) — renvoie triangles orientés comme la boucle
export function fillLoop(P, loop, extraVerts) {
  const n = [0, 0, 0]; let c = [0, 0, 0];
  for (let k = 0; k < loop.length; k++) {
    const i = loop[k], j = loop[(k + 1) % loop.length];
    n[0] += (P[3 * i + 1] - P[3 * j + 1]) * (P[3 * i + 2] + P[3 * j + 2]);
    n[1] += (P[3 * i + 2] - P[3 * j + 2]) * (P[3 * i] + P[3 * j]);
    n[2] += (P[3 * i] - P[3 * j]) * (P[3 * i + 1] + P[3 * j + 1]);
    c[0] += P[3 * i]; c[1] += P[3 * i + 1]; c[2] += P[3 * i + 2];
  }
  c = c.map((v) => v / loop.length);
  const ln = Math.hypot(...n) || 1; const nn = n.map((v) => v / ln);
  let e1 = Math.abs(nn[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]; const d = e1[0] * nn[0] + e1[1] * nn[1] + e1[2] * nn[2];
  e1 = [e1[0] - d * nn[0], e1[1] - d * nn[1], e1[2] - d * nn[2]]; const l1 = Math.hypot(...e1); e1 = e1.map((v) => v / l1);
  const e2 = [nn[1] * e1[2] - nn[2] * e1[1], nn[2] * e1[0] - nn[0] * e1[2], nn[0] * e1[1] - nn[1] * e1[0]];
  const flat = [];
  for (const i of loop) { const x = P[3 * i] - c[0], y = P[3 * i + 1] - c[1], z = P[3 * i + 2] - c[2]; flat.push(x * e1[0] + y * e1[1] + z * e1[2], x * e2[0] + y * e2[1] + z * e2[2]); }
  const tr = earcut(flat, null, 2);
  const out = [];
  if (tr.length / 3 === loop.length - 2) {
    for (let k = 0; k < tr.length; k += 3) {
      const a = loop[tr[k]], b = loop[tr[k + 1]], cc = loop[tr[k + 2]];
      // orientation : comme la boucle (normale de Newell)
      const ux = P[3 * b] - P[3 * a], uy = P[3 * b + 1] - P[3 * a + 1], uz = P[3 * b + 2] - P[3 * a + 2];
      const vx = P[3 * cc] - P[3 * a], vy = P[3 * cc + 1] - P[3 * a + 1], vz = P[3 * cc + 2] - P[3 * a + 2];
      const dd = (uy * vz - uz * vy) * nn[0] + (uz * vx - ux * vz) * nn[1] + (ux * vy - uy * vx) * nn[2];
      if (dd >= 0) out.push(a, b, cc); else out.push(a, cc, b);
    }
    return out;
  }
  // repli : éventail depuis un sommet ajouté au centroïde
  if (!extraVerts) return null;
  const ci = extraVerts.add(c);
  for (let k = 0; k < loop.length; k++) out.push(loop[k], loop[(k + 1) % loop.length], ci);
  return out;
}

/**
 * opts: tol (soudure), minFrac (îles < fraction supprimées), fill (boucher les trous),
 *       keepOpen(loop, P) -> true pour laisser une boucle ouverte, closeOrient (orienter vers l'extérieur)
 */
export function repairMesh(P0, I0, opts = {}) {
  const tol = opts.tol ?? 1e-4; const rep = { welded: 0, degenerate: 0, duplicate: 0, nonManifold: 0, islands: 0, flipped: 0, holes: 0 };
  let { P, I } = weldTol(P0, I0, tol);
  rep.welded = P0.length / 3 - P.length / 3;
  // dégénérés + doublons
  const seen = new Map(); let T = [];
  for (let t = 0; t < I.length / 3; t++) {
    const a = I[3 * t], b = I[3 * t + 1], c = I[3 * t + 2];
    if (a === b || b === c || a === c || triArea2(P, a, b, c) < 1e-12) { rep.degenerate++; continue; }
    const s = [a, b, c].sort((x, y) => x - y).join(',');
    if (seen.has(s)) { rep.duplicate++; const o = seen.get(s); if (o >= 0) { T[o] = null; seen.set(s, -1); } continue; } // paire opposée = lamelle : on retire les deux
    seen.set(s, T.length); T.push([a, b, c]);
  }
  T = T.filter(Boolean);
  // arêtes non-manifold : on retire les triangles qui les portent (puis bouchage)
  for (let pass = 0; pass < 3; pass++) {
    const ef = edgeFaces(T.flat()); const bad = new Set();
    for (const l of ef.values()) if (l.length > 2) for (const t of l) bad.add(t);
    if (!bad.size) break; rep.nonManifold += bad.size; T = T.filter((_, i) => !bad.has(i));
  }
  // composantes connexes (par arêtes)
  let It = Uint32Array.from(T.flat()); const nt = It.length / 3;
  const ef = edgeFaces(It); const comp = new Int32Array(nt).fill(-1); const sizes = [];
  for (let s = 0; s < nt; s++) {
    if (comp[s] >= 0) continue; const id = sizes.length; let n = 0; const st = [s]; comp[s] = id;
    while (st.length) { const t = st.pop(); n++; for (let k = 0; k < 3; k++) { for (const u of ef.get(key(It[3 * t + k], It[3 * t + (k + 1) % 3]))) if (comp[u] < 0) { comp[u] = id; st.push(u); } } }
    sizes.push(n);
  }
  const big = Math.max(...sizes); const minN = (opts.minFrac ?? 0.01) * big;
  const keepT = []; for (let t = 0; t < nt; t++) if (sizes[comp[t]] >= minN) keepT.push(t); else rep.islands++;
  // orientation cohérente par propagation
  const flip = new Int8Array(nt).fill(-1);
  const tri = (t) => [It[3 * t], It[3 * t + 1], It[3 * t + 2]];
  const keepSet = new Uint8Array(nt); for (const t of keepT) keepSet[t] = 1;
  for (const s of keepT) {
    if (flip[s] >= 0) continue; flip[s] = 0; const st = [s];
    while (st.length) {
      const t = st.pop(); const v = tri(t); if (flip[t]) v.reverse();
      for (let k = 0; k < 3; k++) {
        const a = v[k], b = v[(k + 1) % 3];
        for (const u of ef.get(key(a, b))) {
          if (u === t || !keepSet[u] || flip[u] >= 0) continue;
          const w = tri(u); let same = false; for (let j = 0; j < 3; j++) if (w[j] === a && w[(j + 1) % 3] === b) same = true;
          flip[u] = same ? 1 : 0; if (same) rep.flipped++; st.push(u);
        }
      }
    }
  }
  let out = []; for (const t of keepT) { const v = tri(t); if (flip[t] === 1) v.reverse(); out.push(...v); }
  // trous
  const Pl = Array.from(P); const extra = { add: (c) => { Pl.push(...c); return Pl.length / 3 - 1; } };
  if (opts.fill !== false) {
    const { loops } = boundaryLoops(Uint32Array.from(out));
    for (const loop of loops) {
      if (opts.keepOpen && opts.keepOpen(loop, Pl)) continue;
      const rl = loop.slice().reverse(); // le bouchon a le sens opposé au bord
      const f = fillLoop(Pl, rl, extra); if (f) { out.push(...f); rep.holes++; }
    }
  }
  let Pf = Float64Array.from(Pl), If = Uint32Array.from(out);
  // orientation globale vers l'extérieur (volume signé)
  if (opts.closeOrient !== false) {
    let vol = 0; for (let t = 0; t < If.length; t += 3) { const a = 3 * If[t], b = 3 * If[t + 1], c = 3 * If[t + 2]; vol += Pf[a] * (Pf[b + 1] * Pf[c + 2] - Pf[b + 2] * Pf[c + 1]) - Pf[a + 1] * (Pf[b] * Pf[c + 2] - Pf[b + 2] * Pf[c]) + Pf[a + 2] * (Pf[b] * Pf[c + 1] - Pf[b + 1] * Pf[c]); }
    if (vol < 0 && opts.allowGlobalFlip !== false) { for (let t = 0; t < If.length; t += 3) { const x = If[t + 1]; If[t + 1] = If[t + 2]; If[t + 2] = x; } rep.globalFlip = true; }
  }
  rep.tris = If.length / 3;
  return { positions: Pf, indices: If, report: rep };
}
export function reportText(r) {
  const parts = [];
  if (r.welded) parts.push(`${r.welded} sommets soudés`);
  if (r.degenerate) parts.push(`${r.degenerate} triangles dégénérés`);
  if (r.duplicate) parts.push(`${r.duplicate} doublons`);
  if (r.nonManifold) parts.push(`${r.nonManifold} triangles non-manifold retirés`);
  if (r.islands) parts.push(`${r.islands} triangles isolés`);
  if (r.flipped) parts.push(`${r.flipped} triangles réorientés`);
  if (r.holes) parts.push(`${r.holes} trous bouchés`);
  return parts.length ? parts.join(', ') : 'maillage sain';
}
