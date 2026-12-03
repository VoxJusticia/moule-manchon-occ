// Outils maillage : soudure des sommets, normales, adjacence, STL
export function weld(positions, indices, tol = 1e-4) {
  const inv = 1 / tol; const map = new Map();
  const nv = positions.length / 3; const remap = new Uint32Array(nv); const out = [];
  for (let i = 0; i < nv; i++) {
    const x = positions[3 * i], y = positions[3 * i + 1], z = positions[3 * i + 2];
    const key = Math.round(x * inv) + ',' + Math.round(y * inv) + ',' + Math.round(z * inv);
    let k = map.get(key);
    if (k === undefined) { k = out.length / 3; map.set(key, k); out.push(x, y, z); }
    remap[i] = k;
  }
  const idx = [];
  for (let t = 0; t < indices.length; t += 3) {
    const a = remap[indices[t]], b = remap[indices[t + 1]], c = remap[indices[t + 2]];
    if (a !== b && b !== c && a !== c) idx.push(a, b, c);
  }
  return { positions: new Float32Array(out), indices: new Uint32Array(idx) };
}
export function vertexNormals(P, I) {
  const n = new Float64Array(P.length);
  for (let t = 0; t < I.length; t += 3) {
    const a = I[t] * 3, b = I[t + 1] * 3, c = I[t + 2] * 3;
    const ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2];
    const vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    const nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    for (const k of [a, b, c]) { n[k] += nx; n[k + 1] += ny; n[k + 2] += nz; }
  }
  normalize(n); return n;
}
export function normalize(n) { for (let i = 0; i < n.length; i += 3) { const l = Math.hypot(n[i], n[i + 1], n[i + 2]) || 1; n[i] /= l; n[i + 1] /= l; n[i + 2] /= l; } }
export function adjacency(nv, I) {
  const sets = Array.from({ length: nv }, () => new Set());
  for (let t = 0; t < I.length; t += 3) { const a = I[t], b = I[t + 1], c = I[t + 2]; sets[a].add(b).add(c); sets[b].add(a).add(c); sets[c].add(a).add(b); }
  const start = new Uint32Array(nv + 1); let tot = 0;
  for (let i = 0; i < nv; i++) { start[i] = tot; tot += sets[i].size; } start[nv] = tot;
  const list = new Uint32Array(tot); for (let i = 0; i < nv; i++) { let k = start[i]; for (const j of sets[i]) list[k++] = j; }
  return { start, list };
}
// lissage laplacien d'un champ (dim composantes)
export function smoothField(f, dim, adj, iters, lambda = 0.5, fixed) {
  const nv = adj.start.length - 1; let a = Float64Array.from(f), b = new Float64Array(f.length);
  for (let it = 0; it < iters; it++) {
    for (let i = 0; i < nv; i++) {
      const s = adj.start[i], e = adj.start[i + 1];
      if ((fixed && fixed[i]) || e === s) { for (let d = 0; d < dim; d++) b[i * dim + d] = a[i * dim + d]; continue; }
      for (let d = 0; d < dim; d++) {
        let acc = 0; for (let k = s; k < e; k++) acc += a[adj.list[k] * dim + d];
        b[i * dim + d] = a[i * dim + d] * (1 - lambda) + lambda * acc / (e - s);
      }
    }
    [a, b] = [b, a];
  }
  return a;
}
export function toBinarySTL(P, I) {
  const nt = I.length / 3; const buf = new ArrayBuffer(84 + nt * 50); const dv = new DataView(buf);
  dv.setUint32(80, nt, true); let o = 84;
  for (let t = 0; t < nt; t++) {
    const a = I[3 * t] * 3, b = I[3 * t + 1] * 3, c = I[3 * t + 2] * 3;
    const ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2], vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx; const l = Math.hypot(nx, ny, nz) || 1;
    dv.setFloat32(o, nx / l, true); dv.setFloat32(o + 4, ny / l, true); dv.setFloat32(o + 8, nz / l, true); o += 12;
    for (const k of [a, b, c]) { dv.setFloat32(o, P[k], true); dv.setFloat32(o + 4, P[k + 1], true); dv.setFloat32(o + 8, P[k + 2], true); o += 12; }
    o += 2;
  }
  return new Uint8Array(buf);
}
export function parseSTL(buf) {
  const u8 = new Uint8Array(buf); const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const head = new TextDecoder().decode(u8.slice(0, 256));
  const nt = u8.byteLength >= 84 ? dv.getUint32(80, true) : 0;
  if (!(head.trimStart().startsWith('solid') && 84 + nt * 50 !== u8.byteLength)) {
    const P = new Float32Array(nt * 9); let o = 84;
    for (let t = 0; t < nt; t++) { o += 12; for (let k = 0; k < 9; k++) { P[t * 9 + k] = dv.getFloat32(o, true); o += 4; } o += 2; }
    const I = new Uint32Array(nt * 3); for (let i = 0; i < I.length; i++) I[i] = i; return weld(P, I);
  }
  const txt = new TextDecoder().decode(u8); const v = []; const re = /vertex\s+([-+\d.eE]+)\s+([-+\d.eE]+)\s+([-+\d.eE]+)/g; let m;
  while ((m = re.exec(txt))) v.push(+m[1], +m[2], +m[3]);
  const I = new Uint32Array(v.length / 3); for (let i = 0; i < I.length; i++) I[i] = i;
  return weld(new Float32Array(v), I);
}
