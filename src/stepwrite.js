// Export STEP (AP214) d'un solide maillé : les triangles coplanaires voisins sont fusionnés
// en faces planes (plaque, cadre, fonds…), le reste reste en facettes.

// supprime les triangles d'aire nulle (sommet sur l'arête opposée) en coupant le voisin
export function fixDegenerate(P, I0) {
  let T = []; for (let t = 0; t < I0.length; t += 3) T.push([I0[t], I0[t + 1], I0[t + 2]]);
  const len = (a, b) => Math.hypot(P[3 * a] - P[3 * b], P[3 * a + 1] - P[3 * b + 1], P[3 * a + 2] - P[3 * b + 2]);
  const area = (t) => { const [a, b, c] = t; const ux = P[3 * b] - P[3 * a], uy = P[3 * b + 1] - P[3 * a + 1], uz = P[3 * b + 2] - P[3 * a + 2], vx = P[3 * c] - P[3 * a], vy = P[3 * c + 1] - P[3 * a + 1], vz = P[3 * c + 2] - P[3 * a + 2]; return Math.hypot(uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx); };
  for (let pass = 0; pass < 6; pass++) {
    const ek = (a, b) => a + ',' + b; const he = new Map(); T.forEach((t, i) => { if (t) for (let k = 0; k < 3; k++) he.set(ek(t[k], t[(k + 1) % 3]), i); });
    let changed = 0;
    for (let i = 0; i < T.length; i++) {
      const t = T[i]; if (!t) continue; const L = Math.max(len(t[0], t[1]), len(t[1], t[2]), len(t[2], t[0]));
      if (area(t) > 1e-7 * L * L && area(t) > 1e-12) continue;
      // arête la plus longue a->b, sommet c entre les deux
      let k = 0; for (let j = 1; j < 3; j++) if (len(t[j], t[(j + 1) % 3]) > len(t[k], t[(k + 1) % 3])) k = j;
      const a = t[k], b = t[(k + 1) % 3], c = t[(k + 2) % 3];
      const j = he.get(ek(b, a)); if (j === undefined || !T[j] || j === i) continue;
      const X = T[j]; const d = X.find((v) => v !== a && v !== b);
      T[i] = null; T[j] = null; T.push([b, c, d], [c, a, d]); changed++;
      for (const v of [ek(a, b), ek(b, c), ek(c, a), ek(b, a)]) he.delete(v);
    }
    T = T.filter(Boolean); if (!changed) break;
  }
  return Uint32Array.from(T.flat());
}

export function meshToStep(P, I, name = 'Corps', opts = {}) {
  I = fixDegenerate(P, I);
  const angTol = opts.angTol ?? 1e-4, distTol = opts.distTol ?? 1e-3;
  const nt = I.length / 3;
  const N = new Float64Array(nt * 3), D = new Float64Array(nt); const deg = new Uint8Array(nt);
  for (let t = 0; t < nt; t++) {
    const a = 3 * I[3 * t], b = 3 * I[3 * t + 1], c = 3 * I[3 * t + 2];
    const ux = P[b] - P[a], uy = P[b + 1] - P[a + 1], uz = P[b + 2] - P[a + 2], vx = P[c] - P[a], vy = P[c + 1] - P[a + 1], vz = P[c + 2] - P[a + 2];
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx; const l = Math.hypot(nx, ny, nz);
    const lu = Math.hypot(ux, uy, uz), lv = Math.hypot(vx, vy, vz); deg[t] = l < 1e-9 * Math.max(1e-12, lu * lv) * 1e3 || l < 1e-10 ? 1 : 0;
    const L = l || 1; nx /= L; ny /= L; nz /= L; N[3 * t] = nx; N[3 * t + 1] = ny; N[3 * t + 2] = nz; D[t] = nx * P[a] + ny * P[a + 1] + nz * P[a + 2];
  }
  // arêtes -> triangles
  const ekey = (a, b) => (a < b ? a * 4294967296 + b : b * 4294967296 + a);
  const ef = new Map();
  for (let t = 0; t < nt; t++) for (let k = 0; k < 3; k++) { const kk = ekey(I[3 * t + k], I[3 * t + (k + 1) % 3]); const l = ef.get(kk); if (l) l.push(t); else ef.set(kk, [t]); }
  // regroupement coplanaire
  const grp = new Int32Array(nt).fill(-1); const groups = [];
  for (let s = 0; s < nt; s++) {
    if (grp[s] >= 0 || deg[s]) continue; const id = groups.length; const list = [s]; grp[s] = id; const st = [s];
    while (st.length) {
      const t = st.pop();
      for (let k = 0; k < 3; k++) {
        for (const u of ef.get(ekey(I[3 * t + k], I[3 * t + (k + 1) % 3]))) {
          if (grp[u] >= 0 || deg[u]) continue;
          if (N[3 * u] * N[3 * s] + N[3 * u + 1] * N[3 * s + 1] + N[3 * u + 2] * N[3 * s + 2] < 1 - angTol) continue;
          if (Math.abs(D[u] - D[s]) > distTol) continue;
          grp[u] = id; list.push(u); st.push(u);
        }
      }
    }
    groups.push(list);
  }
  // triangles dégénérés (aire nulle) : rattachés à un groupe voisin (ils sont dans n'importe quel plan)
  for (let pass = 0; pass < 5; pass++) {
    let left = 0;
    for (let t = 0; t < nt; t++) {
      if (grp[t] >= 0) continue; let g = -1;
      for (let k = 0; k < 3 && g < 0; k++) for (const u of ef.get(ekey(I[3 * t + k], I[3 * t + (k + 1) % 3]))) if (u !== t && grp[u] >= 0) { g = grp[u]; break; }
      if (g >= 0) { grp[t] = g; groups[g].push(t); } else left++;
    }
    if (!left) break;
  }
  // écriture
  const L = []; let id = 0; const E = (s) => { id++; L.push(`#${id}=${s};`); return id; };
  const f = (v) => { const s = (+v).toPrecision(10); return s.includes('.') || s.includes('e') ? s.replace('e', 'E') : s + '.'; };
  const ctx = E("APPLICATION_CONTEXT('core data for automotive mechanical design processes')");
  E(`APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#${ctx})`);
  const pctx = E(`PRODUCT_CONTEXT('',#${ctx},'mechanical')`);
  const prod = E(`PRODUCT('${name}','${name}','',(#${pctx}))`);
  const pdf = E(`PRODUCT_DEFINITION_FORMATION('','',#${prod})`);
  const pdc = E(`PRODUCT_DEFINITION_CONTEXT('part definition',#${ctx},'design')`);
  const pd = E(`PRODUCT_DEFINITION('design','',#${pdf},#${pdc})`);
  const pds = E(`PRODUCT_DEFINITION_SHAPE('','',#${pd})`);
  const lu = E('(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))');
  const au = E('(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))');
  const su = E('(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())');
  const unc = E(`UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-05),#${lu},'distance_accuracy_value','confusion accuracy')`);
  const gctx = E(`(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#${unc}))GLOBAL_UNIT_ASSIGNED_CONTEXT((#${lu},#${au},#${su}))REPRESENTATION_CONTEXT('Context3D','3D Context with UNIT and UNCERTAINTY'))`);
  const o0 = E("CARTESIAN_POINT('',(0.,0.,0.))"); const z0 = E("DIRECTION('',(0.,0.,1.))"); const x0 = E("DIRECTION('',(1.,0.,0.))");
  const ax0 = E(`AXIS2_PLACEMENT_3D('',#${o0},#${z0},#${x0})`);
  const vtx = new Map(); const V = (i) => { let r = vtx.get(i); if (r) return r; const p = E(`CARTESIAN_POINT('',(${f(P[3 * i])},${f(P[3 * i + 1])},${f(P[3 * i + 2])}))`); r = E(`VERTEX_POINT('',#${p})`); vtx.set(i, r); return r; };
  const edges = new Map();
  const EC = (a, b) => { // renvoie [edge_curve, sens]
    const kk = ekey(a, b); let e = edges.get(kk);
    if (!e) {
      const lo = Math.min(a, b), hi = Math.max(a, b);
      const dx = P[3 * hi] - P[3 * lo], dy = P[3 * hi + 1] - P[3 * lo + 1], dz = P[3 * hi + 2] - P[3 * lo + 2]; const l = Math.hypot(dx, dy, dz) || 1;
      const p = E(`CARTESIAN_POINT('',(${f(P[3 * lo])},${f(P[3 * lo + 1])},${f(P[3 * lo + 2])}))`);
      const d = E(`DIRECTION('',(${f(dx / l)},${f(dy / l)},${f(dz / l)}))`); const vec = E(`VECTOR('',#${d},${f(l)})`);
      const line = E(`LINE('',#${p},#${vec})`);
      e = { id: E(`EDGE_CURVE('',#${V(lo)},#${V(hi)},#${line},.T.)`), lo }; edges.set(kk, e);
    }
    return `ORIENTED_EDGE('',*,*,#${e.id},${a === e.lo ? '.T.' : '.F.'})`;
  };
  const faces = [];
  const emitFace = (loops, t0) => {
    const nx = N[3 * t0], ny = N[3 * t0 + 1], nz = N[3 * t0 + 2]; const a = I[3 * t0];
    let rx = Math.abs(nx) < 0.9 ? 1 : 0, ry = rx ? 0 : 1, rz = 0; const dd = rx * nx + ry * ny + rz * nz; rx -= dd * nx; ry -= dd * ny; rz -= dd * nz; const rl = Math.hypot(rx, ry, rz); rx /= rl; ry /= rl; rz /= rl;
    const po = E(`CARTESIAN_POINT('',(${f(P[3 * a])},${f(P[3 * a + 1])},${f(P[3 * a + 2])}))`);
    const pn = E(`DIRECTION('',(${f(nx)},${f(ny)},${f(nz)}))`); const pr = E(`DIRECTION('',(${f(rx)},${f(ry)},${f(rz)}))`);
    const pl = E(`PLANE('',#${E(`AXIS2_PLACEMENT_3D('',#${po},#${pn},#${pr})`)})`);
    const bounds = loops.map((loop, k) => {
      const oes = loop.map((v, j) => E(EC(v, loop[(j + 1) % loop.length])));
      const el = E(`EDGE_LOOP('',(${oes.map((x) => '#' + x).join(',')}))`);
      return E(`${k === 0 ? 'FACE_OUTER_BOUND' : 'FACE_BOUND'}('',#${el},.T.)`);
    });
    faces.push(E(`ADVANCED_FACE('',(${bounds.map((x) => '#' + x).join(',')}),#${pl},.T.)`));
  };
  for (const g of groups) {
    if (g.length === 1) { const t = g[0]; emitFace([[I[3 * t], I[3 * t + 1], I[3 * t + 2]]], t); continue; }
    const rep = g[0]; // premier triangle = germe non dégénéré
    // bord du groupe
    const inG = new Set(g); const next = new Map(); let pinched = false;
    for (const t of g) for (let k = 0; k < 3; k++) {
      const a = I[3 * t + k], b = I[3 * t + (k + 1) % 3];
      const tris = ef.get(ekey(a, b)); const other = tris.find((u) => u !== t);
      if (other !== undefined && inG.has(other)) continue;
      if (next.has(a)) pinched = true; next.set(a, b);
    }
    let loops = [];
    if (!pinched) {
      const seen = new Set();
      for (const s of next.keys()) { if (seen.has(s)) continue; const loop = []; let c = s; while (!seen.has(c)) { seen.add(c); loop.push(c); c = next.get(c); if (c === undefined) { pinched = true; break; } } loops.push(loop); }
    }
    if (pinched) { if (g.some((t) => deg[t])) { for (const t of g) if (!deg[t]) emitFace([[I[3 * t], I[3 * t + 1], I[3 * t + 2]]], t); continue; } for (const t of g) emitFace([[I[3 * t], I[3 * t + 1], I[3 * t + 2]]], t); continue; }
    // boucle externe = plus grande aire projetée positive
    const nx = N[3 * g[0]], ny = N[3 * g[0] + 1], nz = N[3 * g[0] + 2];
    const area = (loop) => { let sx = 0, sy = 0, sz = 0; for (let k = 0; k < loop.length; k++) { const i = loop[k], j = loop[(k + 1) % loop.length]; sx += P[3 * i + 1] * P[3 * j + 2] - P[3 * i + 2] * P[3 * j + 1]; sy += P[3 * i + 2] * P[3 * j] - P[3 * i] * P[3 * j + 2]; sz += P[3 * i] * P[3 * j + 1] - P[3 * i + 1] * P[3 * j]; } return (sx * nx + sy * ny + sz * nz) / 2; };
    loops = loops.map((l) => [area(l), l]).sort((x, y) => y[0] - x[0]);
    const outers = loops.filter((x) => x[0] > 0);
    if (outers.length !== 1) { if (g.some((t) => deg[t])) { for (const t of g) if (!deg[t]) emitFace([[I[3 * t], I[3 * t + 1], I[3 * t + 2]]], t); continue; } for (const t of g) emitFace([[I[3 * t], I[3 * t + 1], I[3 * t + 2]]], t); continue; }
    emitFace(loops.map((x) => x[1]), g[0]);
  }
  const shell = E(`CLOSED_SHELL('',(${faces.map((x) => '#' + x).join(',')}))`);
  const brep = E(`MANIFOLD_SOLID_BREP('${name}',#${shell})`);
  const rep = E(`ADVANCED_BREP_SHAPE_REPRESENTATION('${name}',(#${ax0},#${brep}),#${gctx})`);
  E(`SHAPE_DEFINITION_REPRESENTATION(#${pds},#${rep})`);
  E(`PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#${prod}))`);
  const head = `ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('${name}'),'2;1');\nFILE_NAME('${name}.step','${new Date().toISOString().slice(0, 19)}',(''),(''),'Moule de manchon','Moule de manchon','');\nFILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n`;
  return { text: head + L.join('\n') + '\nENDSEC;\nEND-ISO-10303-21;\n', faces: faces.length, groups: groups.length };
}
