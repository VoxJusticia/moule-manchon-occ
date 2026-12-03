// Lecteur STEP rapide pour corps maillés (faces planes) + cylindres/cônes simples.
// Renvoie {positions: Float32Array, indices: Uint32Array, unsupported: n, unitScale}
// Les faces d'un type non géré sont comptées dans `unsupported` (on bascule alors sur OCCT).

function splitArgs(s) {
  // découpe "a,b,(c,d),'e,f'" au premier niveau
  const out = []; let depth = 0, cur = '', inStr = false;
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (inStr) { cur += c; if (c === "'") inStr = false; continue; }
    if (c === "'") { inStr = true; cur += c; continue; }
    if (c === '(') { depth++; cur += c; continue; }
    if (c === ')') { depth--; cur += c; continue; }
    if (c === ',' && depth === 0) { out.push(cur.trim()); cur = ''; continue; }
    cur += c;
  }
  if (cur.trim().length) out.push(cur.trim());
  return out;
}
const refList = (s) => (s.match(/#\d+/g) || []).map((r) => +r.slice(1));
const ref = (s) => +s.trim().slice(1);
const nums = (s) => s.replace(/[()]/g, '').split(',').map(Number);

export function parseStep(text, onProgress) {
  // index des entités : id -> [type, argsString]
  const ent = new Map();
  const dataStart = text.indexOf('DATA;');
  const re = /#(\d+)\s*=\s*([A-Z0-9_]*)\s*\(([\s\S]*?)\)\s*;\s*(?=#|ENDSEC)/g;
  re.lastIndex = dataStart;
  let m, count = 0;
  const complex = [];
  while ((m = re.exec(text))) {
    if (m[2] === '') complex.push(+m[1]);
    ent.set(+m[1], [m[2], m[3]]);
    if ((++count & 0x3ffff) === 0 && onProgress) onProgress('analyse ' + count);
  }
  // unité de longueur
  let unitScale = 1;
  const um = text.match(/SI_UNIT\s*\(\s*(\.[A-Z]+\.|\$)\s*,\s*\.METRE\.\s*\)/);
  if (um) {
    const p = um[1];
    unitScale = p === '.MILLI.' ? 1 : p === '.CENTI.' ? 10 : p === '.DECI.' ? 100 : p === '$' ? 1000 : p === '.MICRO.' ? 1e-3 : 1;
  }
  if (/CONVERSION_BASED_UNIT\s*\(\s*'INCH'/i.test(text)) unitScale = 25.4;

  const pointCache = new Map();
  const point = (id) => {
    let p = pointCache.get(id);
    if (p) return p;
    const e = ent.get(id);
    if (e[0] === 'VERTEX_POINT') { p = point(ref(splitArgs(e[1])[1])); }
    else { const a = splitArgs(e[1]); p = nums(a[1]); }
    pointCache.set(id, p);
    return p;
  };
  const dir = (id) => { const a = splitArgs(ent.get(id)[1]); const v = nums(a[1]); const l = Math.hypot(...v); return v.map((x) => x / l); };
  const axis2 = (id) => {
    const a = splitArgs(ent.get(id)[1]);
    const o = point(ref(a[1]));
    const z = a[2] && a[2] !== '$' ? dir(ref(a[2])) : [0, 0, 1];
    let x = a[3] && a[3] !== '$' ? dir(ref(a[3])) : (Math.abs(z[0]) < 0.9 ? [1, 0, 0] : [0, 1, 0]);
    // orthonormalise x
    const d = x[0] * z[0] + x[1] * z[1] + x[2] * z[2];
    x = [x[0] - d * z[0], x[1] - d * z[1], x[2] - d * z[2]];
    const lx = Math.hypot(...x); x = x.map((v) => v / lx);
    const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]];
    return { o, x, y, z };
  };
  const toLocal = (ax, p) => { const d = [p[0] - ax.o[0], p[1] - ax.o[1], p[2] - ax.o[2]]; return [dot(d, ax.x), dot(d, ax.y), dot(d, ax.z)]; };
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  // échantillonne une arête orientée -> liste de points (sans le dernier)
  const edgePts = (oeId) => {
    const oa = splitArgs(ent.get(oeId)[1]);
    const ecId = ref(oa[3]);
    const fwd = oa[4].includes('T');
    const ea = splitArgs(ent.get(ecId)[1]);
    const v1 = point(ref(ea[1])), v2 = point(ref(ea[2]));
    const cId = ref(ea[3]); const same = ea[4].includes('T');
    const [ctype, cargs] = ent.get(cId);
    let pts;
    if (ctype === 'CIRCLE' || ctype === 'ELLIPSE') {
      const ca = splitArgs(cargs);
      const ax = axis2(ref(ca[1]));
      const r1 = +ca[2], r2 = ctype === 'ELLIPSE' ? +ca[3] : r1;
      const ang = (p) => { const l = toLocal(ax, p); return Math.atan2(l[1] / r2, l[0] / r1); };
      let a1 = ang(v1), a2 = ang(v2);
      const closed = Math.hypot(v1[0] - v2[0], v1[1] - v2[1], v1[2] - v2[2]) < 1e-7;
      // sens de parcours de la courbe : croissant si same
      let span;
      if (same) { span = a2 - a1; while (span <= 1e-9) span += 2 * Math.PI; if (closed) span = 2 * Math.PI; }
      else { span = a2 - a1; while (span >= -1e-9) span -= 2 * Math.PI; if (closed) span = -2 * Math.PI; }
      const n = Math.max(2, Math.ceil(Math.abs(span) / (Math.PI / 36) * Math.max(1, Math.sqrt(Math.max(r1, r2) / 10))));
      pts = [];
      for (let i = 0; i < n; i++) {
        const t = a1 + span * i / n;
        const c = Math.cos(t) * r1, s = Math.sin(t) * r2;
        pts.push([ax.o[0] + c * ax.x[0] + s * ax.y[0], ax.o[1] + c * ax.x[1] + s * ax.y[1], ax.o[2] + c * ax.x[2] + s * ax.y[2]]);
      }
      pts.push(v2);
    } else if (ctype === 'LINE') {
      pts = [v1, v2];
    } else {
      pts = null; // courbe non gérée
    }
    if (!pts) return null;
    if (!fwd) pts = pts.slice().reverse();
    pts.pop();
    return pts;
  };

  const loopPts = (boundId) => {
    const ba = splitArgs(ent.get(boundId)[1]);
    const loopId = ref(ba[1]);
    const le = ent.get(loopId);
    if (le[0] === 'VERTEX_LOOP') return null;
    const oes = refList(splitArgs(le[1])[1]);
    const pts = [];
    for (const oe of oes) { const p = edgePts(oe); if (!p) return null; pts.push(...p); }
    return pts;
  };

  const positions = []; const indices = [];
  let unsupported = 0, nFaces = 0;
  const pushTri = (a, b, c, nrm) => {
    const ab = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], ac = [c[0] - a[0], c[1] - a[1], c[2] - a[2]];
    const cr = [ab[1] * ac[2] - ab[2] * ac[1], ab[2] * ac[0] - ab[0] * ac[2], ab[0] * ac[1] - ab[1] * ac[0]];
    const k = positions.length / 3;
    if (dot(cr, nrm) >= 0) positions.push(...a, ...b, ...c); else positions.push(...a, ...c, ...b);
    indices.push(k, k + 1, k + 2);
  };

  for (const [id, [type, args]] of ent) {
    if (type !== 'ADVANCED_FACE' && type !== 'FACE_SURFACE') continue;
    nFaces++;
    if ((nFaces & 0x3fff) === 0 && onProgress) onProgress('faces ' + nFaces);
    const a = splitArgs(args);
    const bounds = refList(a[1]);
    const sId = ref(a[2]); const sameSense = a[3].includes('T');
    const [stype, sargs] = ent.get(sId);
    const loops = []; let bad = false;
    for (const b of bounds) { const p = loopPts(b); if (!p) { bad = true; break; } loops.push(p); }
    if (bad) { unsupported++; continue; }
    if (stype === 'PLANE') {
      const ax = axis2(ref(splitArgs(sargs)[1]));
      const nrm = sameSense ? ax.z : ax.z.map((v) => -v);
      const outer = loops[0];
      if (loops.length === 1 && outer.length === 3) { pushTri(outer[0], outer[1], outer[2], nrm); continue; }
      const flat = [], holes = [], all = [];
      for (let li = 0; li < loops.length; li++) {
        if (li > 0) holes.push(flat.length / 2);
        for (const p of loops[li]) { const l = toLocal(ax, p); flat.push(l[0], l[1]); all.push(p); }
      }
      const tri = earcut(flat, holes, 2);
      for (let i = 0; i < tri.length; i += 3) pushTri(all[tri[i]], all[tri[i + 1]], all[tri[i + 2]], nrm);
    } else if (stype === 'CYLINDRICAL_SURFACE' || stype === 'CONICAL_SURFACE') {
      const sa = splitArgs(sargs);
      const ax = axis2(ref(sa[1]));
      // paramétrage (angle déroulé, hauteur)
      const flat = [], holes = [], all = [];
      let R = +sa[2];
      for (let li = 0; li < loops.length; li++) {
        if (li > 0) holes.push(flat.length / 2);
        let prev = null, acc = 0;
        for (const p of loops[li]) {
          const l = toLocal(ax, p); let t = Math.atan2(l[1], l[0]);
          if (prev !== null) { let d = t - prev; while (d > Math.PI) d -= 2 * Math.PI; while (d < -Math.PI) d += 2 * Math.PI; acc += d; } else acc = t;
          prev = t;
          flat.push(acc * R, l[2]); all.push(p);
        }
      }
      const tri = earcut(flat, holes, 2);
      for (let i = 0; i < tri.length; i += 3) {
        const A = all[tri[i]], B = all[tri[i + 1]], C = all[tri[i + 2]];
        const cen = [(A[0] + B[0] + C[0]) / 3, (A[1] + B[1] + C[1]) / 3, (A[2] + B[2] + C[2]) / 3];
        const l = toLocal(ax, cen); const rl = Math.hypot(l[0], l[1]) || 1;
        let nrm = [(l[0] / rl) * ax.x[0] + (l[1] / rl) * ax.y[0], (l[0] / rl) * ax.x[1] + (l[1] / rl) * ax.y[1], (l[0] / rl) * ax.x[2] + (l[1] / rl) * ax.y[2]];
        if (!sameSense) nrm = nrm.map((v) => -v);
        pushTri(A, B, C, nrm);
      }
    } else {
      unsupported++;
    }
  }
  const pos = new Float32Array(positions);
  if (unitScale !== 1) for (let i = 0; i < pos.length; i++) pos[i] *= unitScale;
  return { positions: pos, indices: new Uint32Array(indices), unsupported, nFaces, unitScale };
}

// ---- earcut (Mapbox, ISC) — version compacte ----
export function earcut(data, holeIndices, dim = 2) {
  const hasHoles = holeIndices && holeIndices.length;
  const outerLen = hasHoles ? holeIndices[0] * dim : data.length;
  let outerNode = linkedList(data, 0, outerLen, dim, true);
  const triangles = [];
  if (!outerNode || outerNode.next === outerNode.prev) return triangles;
  let minX, minY, invSize;
  if (hasHoles) outerNode = eliminateHoles(data, holeIndices, outerNode, dim);
  if (data.length > 80 * dim) {
    minX = Infinity; minY = Infinity; let maxX = -Infinity, maxY = -Infinity;
    for (let i = dim; i < outerLen; i += dim) { const x = data[i], y = data[i + 1]; if (x < minX) minX = x; if (y < minY) minY = y; if (x > maxX) maxX = x; if (y > maxY) maxY = y; }
    invSize = Math.max(maxX - minX, maxY - minY); invSize = invSize !== 0 ? 32767 / invSize : 0;
  }
  earcutLinked(outerNode, triangles, dim, minX, minY, invSize, 0);
  return triangles;
}
function linkedList(data, start, end, dim, clockwise) {
  let last;
  if (clockwise === (signedArea(data, start, end, dim) > 0)) { for (let i = start; i < end; i += dim) last = insertNode(i / dim | 0, data[i], data[i + 1], last); }
  else { for (let i = end - dim; i >= start; i -= dim) last = insertNode(i / dim | 0, data[i], data[i + 1], last); }
  if (last && equals(last, last.next)) { removeNode(last); last = last.next; }
  return last;
}
function filterPoints(start, end) {
  if (!start) return start; if (!end) end = start;
  let p = start, again;
  do { again = false;
    if (!p.steiner && (equals(p, p.next) || area(p.prev, p, p.next) === 0)) { removeNode(p); p = end = p.prev; if (p === p.next) break; again = true; }
    else p = p.next;
  } while (again || p !== end);
  return end;
}
function earcutLinked(ear, triangles, dim, minX, minY, invSize, pass) {
  if (!ear) return;
  if (!pass && invSize) indexCurve(ear, minX, minY, invSize);
  let stop = ear;
  while (ear.prev !== ear.next) {
    const prev = ear.prev, next = ear.next;
    if (invSize ? isEarHashed(ear, minX, minY, invSize) : isEar(ear)) {
      triangles.push(prev.i, ear.i, next.i); removeNode(ear); ear = next.next; stop = next.next; continue;
    }
    ear = next;
    if (ear === stop) {
      if (!pass) earcutLinked(filterPoints(ear), triangles, dim, minX, minY, invSize, 1);
      else if (pass === 1) { ear = cureLocalIntersections(filterPoints(ear), triangles); earcutLinked(ear, triangles, dim, minX, minY, invSize, 2); }
      else if (pass === 2) splitEarcut(ear, triangles, dim, minX, minY, invSize);
      break;
    }
  }
}
function isEar(ear) {
  const a = ear.prev, b = ear, c = ear.next;
  if (area(a, b, c) >= 0) return false;
  const ax = a.x, bx = b.x, cx = c.x, ay = a.y, by = b.y, cy = c.y;
  const x0 = Math.min(ax, bx, cx), y0 = Math.min(ay, by, cy), x1 = Math.max(ax, bx, cx), y1 = Math.max(ay, by, cy);
  let p = c.next;
  while (p !== a) {
    if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1 && pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, p.x, p.y) && area(p.prev, p, p.next) >= 0) return false;
    p = p.next;
  }
  return true;
}
function isEarHashed(ear, minX, minY, invSize) {
  const a = ear.prev, b = ear, c = ear.next;
  if (area(a, b, c) >= 0) return false;
  const ax = a.x, bx = b.x, cx = c.x, ay = a.y, by = b.y, cy = c.y;
  const x0 = Math.min(ax, bx, cx), y0 = Math.min(ay, by, cy), x1 = Math.max(ax, bx, cx), y1 = Math.max(ay, by, cy);
  const minZ = zOrder(x0, y0, minX, minY, invSize), maxZ = zOrder(x1, y1, minX, minY, invSize);
  let p = ear.prevZ, n = ear.nextZ;
  while (p && p.z >= minZ && n && n.z <= maxZ) {
    if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1 && p !== a && p !== c && pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, p.x, p.y) && area(p.prev, p, p.next) >= 0) return false; p = p.prevZ;
    if (n.x >= x0 && n.x <= x1 && n.y >= y0 && n.y <= y1 && n !== a && n !== c && pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, n.x, n.y) && area(n.prev, n, n.next) >= 0) return false; n = n.nextZ;
  }
  while (p && p.z >= minZ) { if (p.x >= x0 && p.x <= x1 && p.y >= y0 && p.y <= y1 && p !== a && p !== c && pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, p.x, p.y) && area(p.prev, p, p.next) >= 0) return false; p = p.prevZ; }
  while (n && n.z <= maxZ) { if (n.x >= x0 && n.x <= x1 && n.y >= y0 && n.y <= y1 && n !== a && n !== c && pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, n.x, n.y) && area(n.prev, n, n.next) >= 0) return false; n = n.nextZ; }
  return true;
}
function cureLocalIntersections(start, triangles) {
  let p = start;
  do { const a = p.prev, b = p.next.next;
    if (!equals(a, b) && intersects(a, p, p.next, b) && locallyInside(a, b) && locallyInside(b, a)) { triangles.push(a.i, p.i, b.i); removeNode(p); removeNode(p.next); p = start = b; }
    p = p.next;
  } while (p !== start);
  return filterPoints(p);
}
function splitEarcut(start, triangles, dim, minX, minY, invSize) {
  let a = start;
  do { let b = a.next.next;
    while (b !== a.prev) {
      if (a.i !== b.i && isValidDiagonal(a, b)) {
        let c = splitPolygon(a, b); a = filterPoints(a, a.next); c = filterPoints(c, c.next);
        earcutLinked(a, triangles, dim, minX, minY, invSize, 0); earcutLinked(c, triangles, dim, minX, minY, invSize, 0); return;
      }
      b = b.next;
    }
    a = a.next;
  } while (a !== start);
}
function eliminateHoles(data, holeIndices, outerNode, dim) {
  const queue = [];
  for (let i = 0, len = holeIndices.length; i < len; i++) {
    const start = holeIndices[i] * dim, end = i < len - 1 ? holeIndices[i + 1] * dim : data.length;
    const list = linkedList(data, start, end, dim, false);
    if (list === list.next) list.steiner = true;
    queue.push(getLeftmost(list));
  }
  queue.sort((a, b) => a.x - b.x || a.y - b.y);
  for (let i = 0; i < queue.length; i++) outerNode = eliminateHole(queue[i], outerNode);
  return outerNode;
}
function eliminateHole(hole, outerNode) {
  const bridge = findHoleBridge(hole, outerNode);
  if (!bridge) return outerNode;
  const bridgeReverse = splitPolygon(bridge, hole);
  filterPoints(bridgeReverse, bridgeReverse.next);
  return filterPoints(bridge, bridge.next);
}
function findHoleBridge(hole, outerNode) {
  let p = outerNode; const hx = hole.x, hy = hole.y; let qx = -Infinity, m;
  if (equals(hole, p)) return p;
  do {
    if (equals(hole, p.next)) return p.next;
    if (hy <= p.y && hy >= p.next.y && p.next.y !== p.y) {
      const x = p.x + (hy - p.y) * (p.next.x - p.x) / (p.next.y - p.y);
      if (x <= hx && x > qx) { qx = x; m = p.x < p.next.x ? p : p.next; if (x === hx) return m; }
    }
    p = p.next;
  } while (p !== outerNode);
  if (!m) return null;
  const stop = m, mx = m.x, my = m.y; let tanMin = Infinity;
  p = m;
  do {
    if (hx >= p.x && p.x >= mx && hx !== p.x && pointInTriangle(hy < my ? hx : qx, hy, mx, my, hy < my ? qx : hx, hy, p.x, p.y)) {
      const tan = Math.abs(hy - p.y) / (hx - p.x);
      if (locallyInside(p, hole) && (tan < tanMin || (tan === tanMin && (p.x > m.x || (p.x === m.x && sectorContainsSector(m, p)))))) { m = p; tanMin = tan; }
    }
    p = p.next;
  } while (p !== stop);
  return m;
}
function sectorContainsSector(m, p) { return area(m.prev, m, p.prev) < 0 && area(p.next, m, m.next) < 0; }
function indexCurve(start, minX, minY, invSize) {
  let p = start;
  do { if (p.z === 0) p.z = zOrder(p.x, p.y, minX, minY, invSize); p.prevZ = p.prev; p.nextZ = p.next; p = p.next; } while (p !== start);
  p.prevZ.nextZ = null; p.prevZ = null; sortLinked(p);
}
function sortLinked(list) {
  let numMerges, inSize = 1;
  do { let p = list, e; list = null; let tail = null; numMerges = 0;
    while (p) { numMerges++; let q = p, pSize = 0;
      for (let i = 0; i < inSize; i++) { pSize++; q = q.nextZ; if (!q) break; }
      let qSize = inSize;
      while (pSize > 0 || (qSize > 0 && q)) {
        if (pSize !== 0 && (qSize === 0 || !q || p.z <= q.z)) { e = p; p = p.nextZ; pSize--; } else { e = q; q = q.nextZ; qSize--; }
        if (tail) tail.nextZ = e; else list = e;
        e.prevZ = tail; tail = e;
      }
      p = q;
    }
    tail.nextZ = null; inSize *= 2;
  } while (numMerges > 1);
  return list;
}
function zOrder(x, y, minX, minY, invSize) {
  x = (x - minX) * invSize | 0; y = (y - minY) * invSize | 0;
  x = (x | (x << 8)) & 0x00FF00FF; x = (x | (x << 4)) & 0x0F0F0F0F; x = (x | (x << 2)) & 0x33333333; x = (x | (x << 1)) & 0x55555555;
  y = (y | (y << 8)) & 0x00FF00FF; y = (y | (y << 4)) & 0x0F0F0F0F; y = (y | (y << 2)) & 0x33333333; y = (y | (y << 1)) & 0x55555555;
  return x | (y << 1);
}
function getLeftmost(start) { let p = start, l = start; do { if (p.x < l.x || (p.x === l.x && p.y < l.y)) l = p; p = p.next; } while (p !== start); return l; }
function pointInTriangle(ax, ay, bx, by, cx, cy, px, py) { return (cx - px) * (ay - py) >= (ax - px) * (cy - py) && (ax - px) * (by - py) >= (bx - px) * (ay - py) && (bx - px) * (cy - py) >= (cx - px) * (by - py); }
function pointInTriangleExceptFirst(ax, ay, bx, by, cx, cy, px, py) { return !(ax === px && ay === py) && pointInTriangle(ax, ay, bx, by, cx, cy, px, py); }
function isValidDiagonal(a, b) {
  return a.next.i !== b.i && a.prev.i !== b.i && !intersectsPolygon(a, b) &&
    (locallyInside(a, b) && locallyInside(b, a) && middleInside(a, b) && (area(a.prev, a, b.prev) || area(a, b.prev, b)) || equals(a, b) && area(a.prev, a, a.next) > 0 && area(b.prev, b, b.next) > 0);
}
function area(p, q, r) { return (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y); }
function equals(p1, p2) { return p1.x === p2.x && p1.y === p2.y; }
function intersects(p1, q1, p2, q2) {
  const o1 = sign(area(p1, q1, p2)), o2 = sign(area(p1, q1, q2)), o3 = sign(area(p2, q2, p1)), o4 = sign(area(p2, q2, q1));
  if (o1 !== o2 && o3 !== o4) return true;
  if (o1 === 0 && onSegment(p1, p2, q1)) return true; if (o2 === 0 && onSegment(p1, q2, q1)) return true;
  if (o3 === 0 && onSegment(p2, p1, q2)) return true; if (o4 === 0 && onSegment(p2, q1, q2)) return true;
  return false;
}
function onSegment(p, q, r) { return q.x <= Math.max(p.x, r.x) && q.x >= Math.min(p.x, r.x) && q.y <= Math.max(p.y, r.y) && q.y >= Math.min(p.y, r.y); }
function sign(num) { return num > 0 ? 1 : num < 0 ? -1 : 0; }
function intersectsPolygon(a, b) { let p = a; do { if (p.i !== a.i && p.next.i !== a.i && p.i !== b.i && p.next.i !== b.i && intersects(p, p.next, a, b)) return true; p = p.next; } while (p !== a); return false; }
function locallyInside(a, b) { return area(a.prev, a, a.next) < 0 ? area(a, b, a.next) >= 0 && area(a, a.prev, b) >= 0 : area(a, b, a.prev) < 0 || area(a, a.next, b) < 0; }
function middleInside(a, b) { let p = a, inside = false; const px = (a.x + b.x) / 2, py = (a.y + b.y) / 2; do { if (((p.y > py) !== (p.next.y > py)) && p.next.y !== p.y && (px < (p.next.x - p.x) * (py - p.y) / (p.next.y - p.y) + p.x)) inside = !inside; p = p.next; } while (p !== a); return inside; }
function splitPolygon(a, b) {
  const a2 = createNode(a.i, a.x, a.y), b2 = createNode(b.i, b.x, b.y), an = a.next, bp = b.prev;
  a.next = b; b.prev = a; a2.next = an; an.prev = a2; b2.next = a2; a2.prev = b2; bp.next = b2; b2.prev = bp; return b2;
}
function insertNode(i, x, y, last) { const p = createNode(i, x, y); if (!last) { p.prev = p; p.next = p; } else { p.next = last.next; p.prev = last; last.next.prev = p; last.next = p; } return p; }
function removeNode(p) { p.next.prev = p.prev; p.prev.next = p.next; if (p.prevZ) p.prevZ.nextZ = p.nextZ; if (p.nextZ) p.nextZ.prevZ = p.prevZ; }
function createNode(i, x, y) { return { i, x, y, prev: null, next: null, z: 0, prevZ: null, nextZ: null, steiner: false }; }
function signedArea(data, start, end, dim) { let sum = 0; for (let i = start, j = end - dim; i < end; i += dim) { sum += (data[j] - data[i]) * (data[i + 1] + data[j + 1]); j = i; } return sum; }
