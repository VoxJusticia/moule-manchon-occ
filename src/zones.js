// Zones sur la surface : tracés géodésiques (plus court chemin sur les arêtes),
// découpage de la surface en régions, distance au tracé pour la transition.

export function buildGraph(P, I) {
  const nv = P.length / 3; const deg = new Uint32Array(nv + 1);
  const edges = new Set();
  for (let t = 0; t < I.length; t += 3) for (let k = 0; k < 3; k++) {
    const a = I[t + k], b = I[t + (k + 1) % 3]; const lo = Math.min(a, b), hi = Math.max(a, b);
    const key = lo * 4294967296 + hi; if (edges.has(key)) continue; edges.add(key); deg[lo]++; deg[hi]++;
  }
  const start = new Uint32Array(nv + 1); for (let i = 0; i < nv; i++) start[i + 1] = start[i] + deg[i];
  const nb = new Uint32Array(start[nv]); const w = new Float32Array(start[nv]); const fill = start.slice(0, nv);
  for (const key of edges) {
    const lo = Math.floor(key / 4294967296), hi = key - lo * 4294967296;
    const d = Math.hypot(P[3 * lo] - P[3 * hi], P[3 * lo + 1] - P[3 * hi + 1], P[3 * lo + 2] - P[3 * hi + 2]);
    nb[fill[lo]] = hi; w[fill[lo]++] = d; nb[fill[hi]] = lo; w[fill[hi]++] = d;
  }
  return { nv, start, nb, w, P };
}
class Heap {
  constructor() { this.k = []; this.v = []; }
  push(key, val) { const k = this.k, v = this.v; let i = k.length; k.push(key); v.push(val); while (i > 0) { const p = (i - 1) >> 1; if (k[p] <= key) break; k[i] = k[p]; v[i] = v[p]; i = p; } k[i] = key; v[i] = val; }
  pop() { const k = this.k, v = this.v; const top = v[0]; const lk = k.pop(), lv = v.pop(); const n = k.length; if (n) { let i = 0; while (true) { let c = 2 * i + 1; if (c >= n) break; if (c + 1 < n && k[c + 1] < k[c]) c++; if (k[c] >= lk) break; k[i] = k[c]; v[i] = v[c]; i = c; } k[i] = lk; v[i] = lv; } return top; }
  get size() { return this.k.length; }
}
// plus court chemin A* (heuristique euclidienne)
export function shortestPath(G, a, b, allowed) {
  if (a === b) return [a];
  const { P } = G; const dist = new Float64Array(G.nv).fill(Infinity); const prev = new Int32Array(G.nv).fill(-1);
  const h = (i) => Math.hypot(P[3 * i] - P[3 * b], P[3 * i + 1] - P[3 * b + 1], P[3 * i + 2] - P[3 * b + 2]);
  const H = new Heap(); dist[a] = 0; H.push(h(a), a);
  const done = new Uint8Array(G.nv);
  while (H.size) {
    const u = H.pop(); if (done[u]) continue; done[u] = 1; if (u === b) break;
    for (let k = G.start[u]; k < G.start[u + 1]; k++) {
      const v = G.nb[k]; if (allowed && !allowed[v]) continue; const nd = dist[u] + G.w[k];
      if (nd < dist[v]) { dist[v] = nd; prev[v] = u; H.push(nd + h(v), v); }
    }
  }
  if (prev[b] < 0) return null;
  const path = [b]; let c = b; while (c !== a) { c = prev[c]; path.push(c); } return path.reverse();
}
// chemin fermé passant par les points cliqués
export function closedPath(G, pts, allowed) {
  const out = [];
  for (let k = 0; k < pts.length; k++) {
    const p = shortestPath(G, pts[k], pts[(k + 1) % pts.length], allowed);
    if (!p) return null; out.push(...p.slice(0, -1));
  }
  return out;
}
export function openPath(G, pts, allowed) {
  const out = [];
  for (let k = 0; k + 1 < pts.length; k++) { const p = shortestPath(G, pts[k], pts[k + 1], allowed); if (!p) return out; out.push(...(k ? p.slice(1) : p)); }
  return out.length ? out : pts.slice();
}
// régions séparées par les tracés (sommets barrière exclus)
export function regions(G, barrier, allowed) {
  const lab = new Int32Array(G.nv).fill(-1); const sizes = [];
  for (let s = 0; s < G.nv; s++) {
    if (lab[s] >= 0 || barrier[s] || (allowed && !allowed[s])) continue;
    const id = sizes.length; let n = 0; const st = [s]; lab[s] = id;
    while (st.length) { const u = st.pop(); n++; for (let k = G.start[u]; k < G.start[u + 1]; k++) { const v = G.nb[k]; if (lab[v] < 0 && !barrier[v] && (!allowed || allowed[v])) { lab[v] = id; st.push(v); } } }
    sizes.push(n);
  }
  // petites régions coincées entre les points du tracé : rattachées au tracé
  const minN = Math.max(20, 0.002 * G.nv);
  for (let i = 0; i < G.nv; i++) if (lab[i] >= 0 && sizes[lab[i]] < minN) { barrier[i] = 1; lab[i] = -1; }
  return { lab, sizes };
}
// distance géodésique (approx. graphe) depuis les sommets barrière
export function distFrom(G, barrier, maxD = Infinity) {
  const d = new Float32Array(G.nv).fill(Infinity); const H = new Heap();
  for (let i = 0; i < G.nv; i++) if (barrier[i]) { d[i] = 0; H.push(0, i); }
  while (H.size) {
    const u = H.pop(); const du = d[u]; if (du > maxD) break;
    for (let k = G.start[u]; k < G.start[u + 1]; k++) { const v = G.nb[k]; const nd = du + G.w[k]; if (nd < d[v]) { d[v] = nd; H.push(nd, v); } }
  }
  return d;
}
// largeur de transition auto : pente douce 1:10 (Δ épaisseur × 10), au moins 15 mm
export const autoFalloff = (thick, base) => Math.max(15, 10 * Math.abs(thick - base));
// épaisseur totale par sommet : épaisseur cible pleine sur toute la zone choisie (jamais réduite),
// transition C2 (smootherstep) vers l'épaisseur de base À L'EXTÉRIEUR de la zone
export function zoneField(G, zones, base) {
  const f = new Float64Array(G.nv).fill(base);
  for (const z of zones) {
    if (!z.lab || !z.selected || !z.selected.size) continue;
    const target = z.thick, fall = Math.max(0.01, z.falloff > 0 ? z.falloff : autoFalloff(target, base));
    for (let i = 0; i < G.nv; i++) {
      let v;
      if (z.selected.has(z.lab[i]) || z.barrier[i]) v = target;
      else { const s = Math.min(1, z.dist[i] / fall); const w = 1 - s * s * s * (s * (6 * s - 15) + 10); v = base + (target - base) * w; }
      if (v > f[i]) f[i] = v;
    }
  }
  return f;
}
