"""Congés de la partie organique du moule (coque + anneau du logement), par
morphologie mathématique dans la grille du level-set.

OpenCascade ne sait pas arrondir une arête faite de centaines de facettes ; on
calcule donc les congés sur des champs de distance :

  O   = ouverture_{r_out}(coque ∪ anneau)        arêtes externes arrondies (rayon r_out)
  O'  = O ∪ ( (fermeture_{r_in}(O ∪ Q⁻) \\ Q⁻) ∩ dilatation_{r_in+0,5}(O) )
                                                  angles rentrants arrondis (rayon r_in)

ouverture = dilatation(érosion) : arrondit exactement les arêtes saillantes ;
fermeture = érosion(dilatation) : remplit exactement les angles rentrants (boule roulante),
y compris entre la coque et les pièces paramétriques Q (plaque, fond, cadre, tube, renfort).
Q⁻ = Q érodé de δ : le congé sort des faces de Q avec un petit angle au lieu d'être
tangent, ce qui garde les booléens OpenCascade robustes. Q n'est pas modifié.

Distances : estimation rapide par transformée de distance de la grille, puis calcul
exact (plus proche point de la frontière) seulement dans les fines couches utiles.
"""
from __future__ import annotations

import time

import numpy as np
import shapely
from scipy import ndimage
from scipy.spatial import cKDTree

F32 = np.float32


def _pts(flat, lo, h, shape):
    q = np.stack(np.unravel_index(flat, shape), axis=1)
    return lo + q * h


def _edt_signed(mask, h):
    """Distance signée approchée à la frontière d'un masque (négative dedans)."""
    out = ndimage.distance_transform_edt(~mask).astype(F32) * F32(h)
    inn = ndimage.distance_transform_edt(mask).astype(F32) * F32(h)
    return np.where(mask, -(inn - F32(h / 2)), out - F32(h / 2))


def _bpoints(fieldarr, level, lo, h):
    """Frontière {champ = level} en maillage (pour des distances point-triangle exactes)."""
    from skimage.measure import marching_cubes
    v, f, _, _ = marching_cubes(fieldarr, level=level, spacing=(h, h, h), allow_degenerate=False)
    return (v + lo, f.astype(np.int64))


def _refine(sd, inside, tree, targets, lo, h, win=2.0, restrict=None):
    """Remplace sd par la distance exacte à la frontière (points de `tree`) là où sd est
    à moins de win·h d'une des valeurs cibles."""
    sel = np.zeros(sd.shape, bool)
    for t in targets:
        sel |= np.abs(sd - F32(t)) < win * h
    if restrict is not None:
        sel &= restrict
    idx = np.flatnonzero(sel)
    flat_sd, flat_in = sd.ravel(), inside.ravel()
    from .offset import point_mesh_distance
    Vb, Fb = tree
    for s in range(0, len(idx), 1_000_000):
        w = idx[s:s + 1_000_000]
        d = point_mesh_distance(_pts(w, lo, h, sd.shape), Vb, Fb, k=8).astype(F32)
        flat_sd[w] = np.where(flat_in[w], -d, d)
    return sd


class _BlockMask:
    """Blocs de la grille (côté B voxels) où le calcul est utile ; test rapide
    « une boîte touche-t-elle un bloc actif ? » par tableau de sommes cumulées."""

    def __init__(self, active, lo, h, B=8):
        sh = np.array(active.shape)
        nb = -(-sh // B)
        pad = np.zeros(nb * B, bool)
        pad[:sh[0], :sh[1], :sh[2]] = active
        blk = pad.reshape(nb[0], B, nb[1], B, nb[2], B).any(axis=(1, 3, 5))
        blk = ndimage.binary_dilation(blk, iterations=1)
        self.sat = np.zeros(nb + 1, np.int32)
        self.sat[1:, 1:, 1:] = blk.cumsum(0).cumsum(1).cumsum(2)
        self.lo, self.size, self.nb = np.asarray(lo, float), B * h, nb

    def touches(self, bmin, bmax):
        i0 = np.clip(np.floor((bmin - self.lo) / self.size).astype(int), 0, self.nb)
        i1 = np.clip(np.floor((bmax - self.lo) / self.size).astype(int) + 1, 0, self.nb)
        S = self.sat
        c = (S[i1[:, 0], i1[:, 1], i1[:, 2]] - S[i0[:, 0], i1[:, 1], i1[:, 2]] - S[i1[:, 0], i0[:, 1], i1[:, 2]]
             - S[i1[:, 0], i1[:, 1], i0[:, 2]] + S[i0[:, 0], i0[:, 1], i1[:, 2]] + S[i0[:, 0], i1[:, 1], i0[:, 2]]
             + S[i1[:, 0], i0[:, 1], i0[:, 2]] - S[i0[:, 0], i0[:, 1], i0[:, 2]])
        return c > 0


def subdivide(V, F, maxlen, mask):
    """Découpe 1 -> 4 des triangles plus longs que maxlen ; ne garde que ceux qui touchent
    un bloc actif de `mask` (jonctions en T sans importance : sert à échantillonner)."""
    allV = np.asarray(V, float)
    out = []
    todo = np.asarray(F)
    while len(todo):
        a, b, c = allV[todo[:, 0]], allV[todo[:, 1]], allV[todo[:, 2]]
        L = np.max(np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1),
                             np.linalg.norm(a - c, axis=1)]), axis=0)
        touch = mask.touches(np.minimum(np.minimum(a, b), c), np.maximum(np.maximum(a, b), c))
        big = (L > maxlen) & touch
        out.append(todo[~big & touch])
        t = todo[big]
        if not len(t):
            break
        ab, bc, ca = (allV[t[:, 0]] + allV[t[:, 1]]) / 2, (allV[t[:, 1]] + allV[t[:, 2]]) / 2, (allV[t[:, 2]] + allV[t[:, 0]]) / 2
        n = len(t)
        base = len(allV)
        allV = np.vstack([allV, ab, bc, ca])
        iab, ibc, ica = base + np.arange(n), base + n + np.arange(n), base + 2 * n + np.arange(n)
        todo = np.vstack([np.c_[t[:, 0], iab, ica], np.c_[iab, t[:, 1], ibc], np.c_[ica, ibc, t[:, 2]], np.c_[iab, ibc, ica]])
    return allV, np.vstack(out) if out else np.zeros((0, 3), np.int64)


def sample_with_normals(V, F, spacing, lo=None, hi=None):
    """Points sur les triangles (grille barycentrique) + normale du triangle."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    if lo is not None:
        keep = (np.maximum(np.maximum(a, b), c) >= lo).all(1) & (np.minimum(np.minimum(a, b), c) <= hi).all(1)
        F, a, b, c = F[keep], a[keep], b[keep], c[keep]
    n = np.cross(b - a, c - a)
    ln = np.linalg.norm(n, axis=1)
    ok = ln > 1e-12
    a, b, c, n = a[ok], b[ok], c[ok], n[ok] / ln[ok, None]
    emax = np.max(np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1),
                            np.linalg.norm(a - c, axis=1)]), axis=0)
    nsub = np.maximum(1, np.ceil(emax / spacing).astype(np.int64))
    P, N = [], []
    for k in np.unique(nsub):
        sel = np.where(nsub == k)[0]
        i, j = np.meshgrid(np.arange(k + 1), np.arange(k + 1), indexing="ij")
        m = (i + j) <= k
        u, v = i[m] / k, j[m] / k
        w = 1.0 - u - v
        step = max(1, 4_000_000 // len(u))
        for s in range(0, len(sel), step):
            ss = sel[s:s + step]
            P.append((w[None, :, None] * a[ss][:, None] + u[None, :, None] * b[ss][:, None]
                      + v[None, :, None] * c[ss][:, None]).reshape(-1, 3))
            N.append(np.repeat(n[ss], len(u), axis=0))
    return np.vstack(P), np.vstack(N)


def inside_mask(V, F, lo, h, shape):
    """Intérieur d'un maillage fermé sur la grille, par parité des traversées le long de Z."""
    nx, ny, nz = shape
    cnt = np.zeros((nx * ny * (nz + 1),), np.int32)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    ox, oy = lo[0] + 1.234567e-7 * h, lo[1] + 2.718281e-7 * h   # aucun centre de colonne sur une arête
    tmin = np.minimum(np.minimum(a, b), c)
    tmax = np.maximum(np.maximum(a, b), c)
    i0 = np.clip(np.ceil((tmin[:, 0] - ox) / h).astype(np.int64), 0, nx)
    i1 = np.clip(np.floor((tmax[:, 0] - ox) / h).astype(np.int64), -1, nx - 1)
    j0 = np.clip(np.ceil((tmin[:, 1] - oy) / h).astype(np.int64), 0, ny)
    j1 = np.clip(np.floor((tmax[:, 1] - oy) / h).astype(np.int64), -1, ny - 1)
    ni, nj = i1 - i0 + 1, j1 - j0 + 1
    idx = np.where((ni > 0) & (nj > 0))[0]
    tot = ni[idx] * nj[idx]
    for s in range(0, len(idx), 20000):
        ii, tt = idx[s:s + 20000], tot[s:s + 20000]
        t = np.repeat(ii, tt)
        off = np.arange(tt.sum()) - np.repeat(np.cumsum(tt) - tt, tt)
        ci = i0[t] + off // nj[t]
        cj = j0[t] + off % nj[t]
        px, py = ox + ci * h, oy + cj * h
        ax, ay, bx, by, cx, cy = a[t, 0], a[t, 1], b[t, 0], b[t, 1], c[t, 0], c[t, 1]
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        good = np.abs(d) > 1e-18
        dd = np.where(good, d, 1)
        l1 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / dd
        l2 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / dd
        l3 = 1 - l1 - l2
        ins = good & (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        z = l1 * a[t, 2] + l2 * b[t, 2] + l3 * c[t, 2]
        k = np.clip(np.ceil((z - lo[2]) / h).astype(np.int64), 0, nz)
        flat = (ci[ins] * ny + cj[ins]) * (nz + 1) + k[ins]
        cnt += np.bincount(flat, minlength=cnt.size).astype(np.int32)     # bien plus rapide que add.at
    cnt = cnt.reshape(nx, ny, nz + 1)
    return (np.cumsum(cnt, axis=2, dtype=np.int32)[:, :, :nz] & 1).astype(bool)


def organic_body(field, lev_S, zclip, ring_poly, ring_z1, Vq, Fq, r_in, r_out, delta=0.3, depth=1.5, ring_z0=0.0,
                 log=print):
    """Partie organique du moule avec congés : (V, F) maillage fermé.
    field : sortie de offset_mesh(return_field=True) ; lev_S : iso-valeur de la coque ;
    zclip : coque limitée à z >= zclip ; ring_poly (shapely, plan XY) extrudé de z = 0 à ring_z1 ;
    (Vq, Fq) : maillage fermé des pièces paramétriques Q (déjà arrondies)."""
    from skimage.measure import marching_cubes
    t0 = time.time()
    phi, lo, h, big = field["phi"], np.asarray(field["lo"], float), float(field["h"]), F32(field["big"])
    shape = phi.shape
    zs = (lo[2] + np.arange(shape[2]) * h).astype(F32)

    # -- coque (limitée en z) : exacte près de sa surface, approchée ailleurs
    inS = phi <= F32(lev_S)
    sdS = _edt_signed(inS, h)
    near = (phi < big - F32(1e-3)) & (np.abs(phi - F32(lev_S)) < 2 * h)
    sdS[near] = phi[near] - F32(lev_S)
    sdS = np.maximum(sdS, (F32(zclip) - zs)[None, None, :])
    del inS, near
    # -- anneau : distance exacte (profil 2D extrudé)
    xs = lo[0] + np.arange(shape[0]) * h
    ys = lo[1] + np.arange(shape[1]) * h
    X, Y = np.meshgrid(xs, ys, indexing="ij")
    P2 = shapely.points(X.ravel(), Y.ravel())
    d2 = shapely.distance(ring_poly.boundary, P2).reshape(X.shape).astype(F32)
    sd2 = np.where(shapely.contains_xy(ring_poly, X.ravel(), Y.ravel()).reshape(X.shape), -d2, d2)
    # bas de l'anneau à ring_z0 (dans le fond plein) : jamais coplanaire avec le dessous du moule
    dz = np.maximum(F32(ring_z0) - zs, zs - F32(ring_z1))
    a, b = sd2[:, :, None], dz[None, None, :]
    sdR = np.minimum(np.maximum(a, b), 0) + np.sqrt(np.maximum(a, 0) ** 2 + np.maximum(b, 0) ** 2)
    O0 = np.minimum(sdS, sdR).astype(F32)
    del sdS, sdR, a, b
    log(f"  coque + anneau : champ prêt ({time.time() - t0:.0f} s)")

    # -- ouverture de rayon r_out (arêtes saillantes)
    if r_out > 0:
        in0 = O0 <= 0
        # distance exacte au bord (le champ du décalage sous-estime la distance intérieure)
        sd0 = _refine(_edt_signed(in0, h), in0, _bpoints(O0, 0.0, lo, h), [-r_out], lo, h)
        del in0
        fE = sd0 + F32(r_out)                        # érodé : fE <= 0
        inE = fE <= 0
        sdE = _refine(_edt_signed(inE, h), inE, _bpoints(fE, 0.0, lo, h), [r_out, r_out + r_in], lo, h)
        fO = sdE - F32(r_out)                        # ouvert : fO <= 0
        del sd0, fE, inE, sdE
    else:
        inO = O0 <= 0
        fO = _refine(_edt_signed(inO, h), inO, _bpoints(O0, 0.0, lo, h), [r_in], lo, h)
        near = np.abs(O0) < 2 * h
        fO[near] = O0[near]
        del inO, near
    del O0
    log(f"  arêtes externes arrondies (r = {r_out} mm) ({time.time() - t0:.0f} s)")

    # -- pièces paramétriques Q : signe par parité, distance exacte près de leurs faces
    inQ = inside_mask(Vq, Fq, lo, h, shape)
    sdQ = _edt_signed(inQ, h)
    active = (fO < 2 * r_in + 1 + 2 * h) & (fO > -(r_in + 1))
    Vs_, Fs_ = subdivide(Vq, Fq, 2.0, _BlockMask(active, lo, h))
    S, N = sample_with_normals(Vs_, Fs_, h)
    del Vs_, Fs_, active
    tree = cKDTree(S)
    sel = ((np.abs(sdQ + F32(delta)) < 3 * h) | (np.abs(sdQ - F32(r_in - delta)) < 3 * h)
           | (np.abs(sdQ + F32(depth)) < 3 * h))
    sel &= (fO < 2 * r_in + 1 + 2 * h) & (fO > -(r_in + 1))   # inutile au cœur de la coque
    log(f"  pièces paramétriques : {len(S):,} points, {int(sel.sum()):,} voxels à préciser")
    idx = np.flatnonzero(sel)
    fq, fi = sdQ.ravel(), inQ.ravel()
    for s in range(0, len(idx), 2_000_000):
        w = idx[s:s + 2_000_000]
        Xw = _pts(w, lo, h, shape)
        d, i = tree.query(Xw, k=1, workers=-1)
        sgn = np.where(fi[w], -1.0, 1.0)
        sp = np.einsum("ij,ij->i", Xw - S[i], N[i])        # distance au plan tangent (précise près des faces)
        sp = np.where((np.sign(sp) == sgn) & (np.abs(sp) <= d), sp, sgn * d)
        fq[w] = sp
    del inQ, sel, idx, S, N, tree
    log(f"  pièces paramétriques : distance prête ({time.time() - t0:.0f} s)")

    # -- fermeture de rayon r_in de O ∪ Q⁻
    u = np.minimum(fO, sdQ + F32(delta))
    inU = u <= F32(r_in)
    sdU = _refine(_edt_signed(inU, h), inU, _bpoints(u, float(r_in), lo, h), [-r_in], lo, h,
                  restrict=fO < 2 * r_in + 1)
    f = sdU + F32(r_in)                              # fermeture : f <= 0
    del u, inU, sdU
    # le coin rempli descend jusqu'à `depth` sous la surface de Q (caché dans Q) : pas de biseau
    # en lame de rasoir à son pied ; Q étant déjà arrondi, Q érodé reste arrondi et intérieur
    wedge = np.maximum(np.maximum(f, -(sdQ + F32(depth))), fO - F32(r_in + 0.5))
    final = np.minimum(fO, wedge)
    del f, wedge, sdQ, fO
    V, F, _, _ = marching_cubes(final, level=0.0, spacing=(h, h, h), allow_degenerate=False)
    del final
    V = V + lo
    from .io_occ import weld, signed_volume
    from .offset import _keep_largest_shell, _compact
    V, F = weld(V, F.astype(np.int64), tol=1e-6)
    if signed_volume(V, F) < 0:
        F = F[:, ::-1].copy()
    F = _keep_largest_shell(V, F)
    V, F = _compact(V, F)
    log(f"  coque + anneau raccordés : {len(F):,} triangles ({time.time() - t0:.0f} s)")
    return V, F
