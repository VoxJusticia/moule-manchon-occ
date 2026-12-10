"""Épaississement réel à épaisseur variable (level-set).

Définition exacte utilisée : la peau S porte une épaisseur t(p). Le volume
épaissi est le solide d'origine réuni à toutes les boules B(p, t(p)), p ∈ S :

    g(x) = min_p ( |x - p| - t(p) )         (fonction de distance « pondérée »)
    épaissi = solide ∪ { x : g(x) <= 0 }

Garantie : la boule B(p, t(p)) est entièrement dans le volume épaissi, donc la
distance de n'importe quel point p de la peau à la surface extérieure est
>= t(p). C'est un vrai décalage (au sens de Minkowski, rayon variable), pas un
déplacement de sommets le long de normales : pas de chevauchement dans les
creux, pas d'amincissement sur les bosses.

Étapes : échantillonnage dense de la peau -> grille -> bande étroite ->
g(x) exact par k plus proches voisins -> intérieur / extérieur par
remplissage depuis le bord de la grille -> marching cubes -> maillage fermé.
"""
from __future__ import annotations

import time

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from . import accel


def sample_surface(V, F, T, spacing):
    """Points répartis sur chaque triangle (grille barycentrique), épaisseur interpolée."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    emax = np.max(np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1),
                            np.linalg.norm(a - c, axis=1)]), axis=0)
    nsub = np.maximum(1, np.ceil(emax / spacing).astype(np.int64))
    P, W = [V], [T]
    for n in np.unique(nsub):
        if n == 1:
            continue
        sel = np.where(nsub == n)[0]
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1), indexing="ij")
        m = (i + j) <= n
        ii, jj = i[m], j[m]
        corner = (ii == n) | (jj == n) | ((ii + jj) == 0)   # sommets, déjà dans V
        u, v = ii[~corner] / n, jj[~corner] / n
        w = 1.0 - u - v
        ff = F[sel]
        pts = (w[None, :, None] * V[ff[:, 0]][:, None] + u[None, :, None] * V[ff[:, 1]][:, None]
               + v[None, :, None] * V[ff[:, 2]][:, None]).reshape(-1, 3)
        th = (w[None] * T[ff[:, 0]][:, None] + u[None] * T[ff[:, 1]][:, None]
              + v[None] * T[ff[:, 2]][:, None]).ravel()
        P.append(pts)
        W.append(th)
    return np.vstack(P), np.concatenate(W)


def offset_mesh(V, F, T, h=0.5, log=print, extra=None, band_extra=0.0, return_field=False):
    """Surface extérieure du volume épaissi. V,F : peau fermée orientée vers l'extérieur ;
    T : épaisseur par sommet (mm) ; h : pas de la grille (mm).
    extra : liste d'épaisseurs ajoutées à T (ex. [0, 3] -> cavité et coque de 3 mm) ;
    le même champ sert pour toutes, car g_{T+s} = g_T - s exactement. Renvoie alors une liste."""
    single = extra is None
    extra = [0.0] if single else [float(e) for e in extra]
    from skimage.measure import marching_cubes

    t0 = time.time()
    T = np.asarray(T, float)
    tmax, tmin = float(T.max()), float(T.min())
    if tmin < 2 * h:
        raise ValueError(f"Épaisseur minimale {tmin} mm trop faible pour un pas de grille de {h} mm "
                         f"(il faut au moins 2 × pas)")
    sp = h
    S, ST = sample_surface(V, F, T, spacing=sp)
    log(f"  peau échantillonnée : {len(S):,} points (pas {sp:.2f} mm)")
    # Compensation des deux erreurs qui ne peuvent qu'amincir :
    #  - distance aux échantillons >= distance à la peau : erreur <= sp²/(4·t)
    #  - cordes du marching cubes sous la surface courbe : flèche <= h²/(2·t)
    # On extrait donc l'iso-valeur +comp (le résultat ne peut être qu'à peine plus épais).
    comp = (sp * sp / 4 + h * h / 2) / tmin
    tree = accel.kdtree(S)

    levels = [comp + e for e in extra]
    lmax = max(levels)
    tmaxE = tmax + max(extra)
    pad = tmaxE + 3 * h + band_extra
    lo = V.min(0) - pad
    dims = np.ceil((V.max(0) + pad - lo) / h).astype(int) + 1
    log(f"  grille {dims[0]}×{dims[1]}×{dims[2]} = {np.prod(dims) / 1e6:.1f} M voxels (pas {h} mm)")

    # bande étroite : voxels à moins de tmax + 2h de la peau (distance approchée par EDT)
    occ = np.ones(dims, bool)
    ijk = np.clip(np.round((S - lo) / h).astype(int), 0, dims - 1)
    occ[ijk[:, 0], ijk[:, 1], ijk[:, 2]] = False
    from .accel import edt as _edt
    edt = _edt(occ).astype(np.float32) * h
    del occ
    band = edt <= tmaxE + 3 * h          # band_extra n'agrandit que la grille, pas la bande
    del edt
    bidx = np.flatnonzero(band)
    log(f"  bande étroite : {len(bidx) / 1e6:.2f} M voxels")

    big = np.float32(max(10 * h, lmax + 4 * h))
    phi = np.full(np.prod(dims), big, np.float32)
    shape_ = tuple(dims)

    def centers(flat):
        q = np.stack(np.unravel_index(flat, shape_), axis=1)
        return lo + q * h

    # Majorant local de l'épaisseur, centré sur chaque voxel x : max de t sur les
    # échantillons à moins de R1 de x (cube de cellules de 2h). Un échantillon plus
    # loin que R1 donne |x-p| - t(p) >= R1 - tmax = comp + 2h : sans effet utile.
    R1 = lmax + 2 * h + tmax
    c1 = 2 * h
    cell = np.floor((S - lo) / c1).astype(int)
    cmax = np.zeros(cell.max(0) + 1, np.float32)
    np.maximum.at(cmax, (cell[:, 0], cell[:, 1], cell[:, 2]), ST.astype(np.float32))
    cmax = ndimage.maximum_filter(cmax, size=2 * int(np.ceil(R1 / c1)) + 1, mode="constant")
    del cell
    cap = np.float32(lmax + 2 * h)

    def tloc_at(X):
        c = np.floor((X - lo) / c1).astype(int)
        c = np.minimum(c, np.array(cmax.shape) - 1)
        return cmax[c[:, 0], c[:, 1], c[:, 2]]

    # passe 1 : plus proche échantillon
    CH = 2_000_000
    g = np.empty(len(bidx), np.float32)
    lb = np.empty(len(bidx), np.float32)       # minorant certifié de g
    tl = np.empty(len(bidx), np.float32)
    for s in range(0, len(bidx), CH):
        X = centers(bidx[s:s + CH])
        d, i = tree.query(X, k=1, workers=-1)
        g[s:s + CH] = d - ST[i]
        tl[s:s + CH] = tloc_at(X)
        lb[s:s + CH] = np.minimum(g[s:s + CH], np.minimum(d - tl[s:s + CH], cap))
    # passes suivantes : g(x) = min(|x-p| - t(p)) certifié exact.
    # Sur les k plus proches : exact ; au-delà de d_k : |x-p| - t(p) >= d_k - tloc.
    # Arrêt quand le minorant rejoint la valeur (exact) ou quand le signe est
    # certain et le voxel loin de l'iso-surface (ne sert pas à l'interpolation).
    def todo_mask(g, lb):
        exact = lb >= g - 1e-6
        near = np.zeros(len(g), bool)
        for lev in levels:   # [lb, g] encadre la vraie valeur
            near |= (lb < lev + 2 * h) & (g > lev - 2 * h)
        return near & ~exact

    todo = np.flatnonzero(todo_mask(g, lb))
    for kk in (16, 64, 256, 1024):
        if not len(todo):
            break
        log(f"  raffinement certifié k={kk} : {len(todo) / 1e6:.3f} M voxels")
        step = max(1, CH * 4 // kk)
        for s in range(0, len(todo), step):
            r = todo[s:s + step]
            X = centers(bidx[r])
            d, i = tree.query(X, k=kk, workers=-1)
            g[r] = np.minimum(g[r], np.min(d - ST[i], axis=1))
            lb[r] = np.maximum(lb[r], np.minimum(g[r], np.minimum(d[:, -1] - tl[r], cap)))
        todo = todo[todo_mask(g[todo], lb[todo])]
    if len(todo):   # cas résiduels : recherche exhaustive dans la boule utile
        log(f"  raffinement exhaustif : {len(todo):,} voxels")
        X = centers(bidx[todo])
        for j, lst in enumerate(tree.query_ball_point(X, r=np.minimum(g[todo], cap) + tl[todo] + 1e-6, workers=-1)):
            if lst:
                lst = np.asarray(lst)
                g[todo[j]] = min(g[todo[j]], np.min(np.linalg.norm(S[lst] - X[j], axis=1) - ST[lst]))
    phi[bidx] = g
    phi = phi.reshape(shape_)
    del g, lb, tl, bidx

    # intérieur du solide : composantes « positives » non reliées au bord de la grille
    lab, n = ndimage.label(phi > comp)
    border = np.unique(np.concatenate([lab[0].ravel(), lab[-1].ravel(), lab[:, 0].ravel(),
                                       lab[:, -1].ravel(), lab[:, :, 0].ravel(), lab[:, :, -1].ravel()]))
    ext = np.zeros(n + 1, bool)
    ext[border] = True
    ext[0] = True
    interior = ~ext[lab]
    phi[interior] = -big
    del lab, interior
    log(f"  champ calculé en {time.time() - t0:.1f} s")

    log(f"  compensation d'iso-valeur : +{comp:.3f} mm")
    from .io_occ import signed_volume, weld
    out = []
    for e, lev in zip(extra, levels):
        verts, faces, _, _ = marching_cubes(phi, level=lev, spacing=(h, h, h), allow_degenerate=False)
        verts = verts + lo
        verts, faces = weld(verts, faces.astype(np.int64), tol=1e-6)
        if signed_volume(verts, faces) < 0:
            faces = faces[:, ::-1].copy()
        faces = _keep_largest_shell(verts, faces)
        verts, faces = _compact(verts, faces)
        log(f"  surface à T+{e:g} mm : {len(faces):,} triangles ({time.time() - t0:.1f} s)")
        out.append((verts, faces))
    res = out[0] if single else out
    if return_field:
        return res, dict(phi=phi, lo=lo, h=h, comp=comp, levels=levels, big=float(big))
    return res


def _compact(V, F):
    used = np.unique(F)
    remap = -np.ones(len(V), np.int64)
    remap[used] = np.arange(len(used))
    return V[used], remap[F]


def _keep_largest_shell(V, F):
    """Supprime d'éventuelles petites coques parasites (bulles internes)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    n = len(V)
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]]])
    G = coo_matrix((np.ones(len(e)), (e[:, 0], e[:, 1])), shape=(n, n))
    nc, lab = connected_components(G, directed=False)
    if nc == 1:
        return F
    fl = lab[F[:, 0]]
    cnt = np.bincount(fl, minlength=nc)
    return F[fl == np.argmax(cnt)]


def decimate(V, F, target_tris, log=print):
    """Réduction du nombre de triangles (quadrique VTK). La surface reste fermée."""
    import pyvista as pv
    m = pv.PolyData(V, np.hstack([np.full((len(F), 1), 3), F]).ravel())
    red = 1.0 - target_tris / len(F)
    if red <= 0:
        return V, F
    out = m.decimate(red, volume_preservation=True)
    F2 = out.faces.reshape(-1, 4)[:, 1:].astype(np.int64)
    log(f"  décimation : {len(F):,} -> {len(F2):,} triangles")
    return np.asarray(out.points, float), F2


# ------------------------------------------------------------------ mesure
def point_mesh_distance(Q, V, F, k=12):
    """Distance exacte (point-triangle) des points Q à la surface (V,F),
    triangles candidats = ceux incidents aux k sommets les plus proches.
    Calcul sur la carte graphique NVIDIA si disponible, sinon sur tous les cœurs (accel.py)."""
    from . import accel
    Q = np.asarray(Q, float)
    tree = accel.kdtree(V)
    _, vi = tree.query(Q, k=k, workers=-1)
    vi = vi.reshape(len(Q), -1)
    # incidence sommet -> triangles (CSR)
    order = np.argsort(F.ravel(), kind="stable")
    tri_of = order // 3
    start = np.searchsorted(F.ravel()[order], np.arange(len(V) + 1))
    deg = np.diff(start)
    maxdeg = int(deg.max())

    def loop_cpu(Qc, vic):
        best = np.full(len(Qc), np.inf)
        for kk in range(vic.shape[1]):
            v = vic[:, kk]
            for j in range(maxdeg):
                has = deg[v] > j
                if not has.any():
                    break
                qi = np.flatnonzero(has)
                t = tri_of[start[v[qi]] + j]
                d = _pt_tri(Qc[qi], V[F[t, 0]], V[F[t, 1]], V[F[t, 2]])
                best[qi] = np.minimum(best[qi], d)
        return best

    return accel.pt_mesh_min(Q, V, F, vi, start, tri_of, loop_cpu)


def _pt_tri(p, a, b, c):
    """Distance point-triangle vectorisée (Ericson, Real-Time Collision Detection)."""
    ab, ac, ap = b - a, c - a, p - a
    d1 = np.einsum("ij,ij->i", ab, ap); d2 = np.einsum("ij,ij->i", ac, ap)
    bp = p - b
    d3 = np.einsum("ij,ij->i", ab, bp); d4 = np.einsum("ij,ij->i", ac, bp)
    cp = p - c
    d5 = np.einsum("ij,ij->i", ab, cp); d6 = np.einsum("ij,ij->i", ac, cp)
    va = d3 * d6 - d5 * d4; vb = d5 * d2 - d1 * d6; vc = d1 * d4 - d3 * d2
    denom = va + vb + vc
    denom = np.where(np.abs(denom) < 1e-30, 1e-30, denom)
    v = vb / denom; w = vc / denom
    res = a + ab * v[:, None] + ac * w[:, None]          # intérieur
    # régions de Voronoï des arêtes / sommets
    m = (d1 <= 0) & (d2 <= 0); res[m] = a[m]
    m = (d3 >= 0) & (d4 <= d3); res[m] = b[m]
    m = (d6 >= 0) & (d5 <= d6); res[m] = c[m]
    m = (vc <= 0) & (d1 >= 0) & (d3 <= 0)
    vv = d1 / np.where(np.abs(d1 - d3) < 1e-30, 1e-30, d1 - d3); res[m] = (a + ab * vv[:, None])[m]
    m = (vb <= 0) & (d2 >= 0) & (d6 <= 0)
    ww = d2 / np.where(np.abs(d2 - d6) < 1e-30, 1e-30, d2 - d6); res[m] = (a + ac * ww[:, None])[m]
    m = (va <= 0) & ((d4 - d3) >= 0) & ((d5 - d6) >= 0)
    ww = (d4 - d3) / np.where(np.abs((d4 - d3) + (d5 - d6)) < 1e-30, 1e-30, (d4 - d3) + (d5 - d6))
    res[m] = (b + (c - b) * ww[:, None])[m]
    return np.linalg.norm(p - res, axis=1)


def _edges_count(F):
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    u, inv, cnt = np.unique(e, axis=0, return_inverse=True, return_counts=True)
    return u, inv.reshape(3, -1).T if False else inv, cnt


def repair_closed(V, F, max_iter=8):
    """Rend un maillage fermé et manifold (au sens des arêtes) : retire les triangles qui
    touchent une arête de bord ou non-manifold, puis rebouche chaque trou en éventail
    autour de son barycentre. Petits défauts locaux seulement (après décimation)."""
    V = np.asarray(V, float)
    F = np.asarray(F, np.int64)
    for _ in range(max_iter):
        e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
        u, inv, cnt = np.unique(e, axis=0, return_inverse=True, return_counts=True)
        inv = inv.ravel()
        bad_e = cnt != 2
        if not bad_e.any():
            return V, F
        bad_f = bad_e[inv].reshape(3, -1).any(0)
        F = F[~bad_f]
        F = _keep_largest_shell(V, F)
        # boucles de bord orientées (arête a->b sans b->a), parcours robuste
        d = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
        s = set(map(tuple, d))
        out = {}
        for a, b in d:
            if (b, a) not in s:
                out.setdefault(int(a), []).append(int(b))
        new_f, newV = [], [V]
        nv = len(V)
        while out:
            st = next(iter(out))
            loop, v = [st], st
            while True:
                nx_ = out[v].pop()
                if not out[v]:
                    del out[v]
                if nx_ == st:
                    break
                loop.append(nx_)
                v = nx_
                if v not in out:
                    loop = None
                    break
            if loop is None or len(loop) < 3:
                continue
            c = V[loop].mean(0)
            newV.append(c[None])
            ci = nv
            nv += 1
            for k in range(len(loop)):
                new_f.append((loop[(k + 1) % len(loop)], loop[k], ci))
        V = np.vstack(newV)
        if new_f:
            F = np.vstack([F, np.array(new_f, np.int64)])
    raise ValueError("maillage non réparable après décimation")


def remesh_uniform(V, F, target_tris, log=print):
    """Remaillage en triangles réguliers, de taille uniforme (regroupement ACVD, bibliothèque pyacvd),
    sommets reprojetés sur la surface d'origine. Plus simple à reprendre dans un logiciel de CAO
    que la décimation, qui étire les triangles sur les parois planes. None si pyacvd est absent."""
    import os
    # facultatif (MORPHEUS_REMAILLAGE=1) : à l'essai, la coque uniforme fait parfois échouer le premier
    # assemblage OpenCascade (repli bien plus long) et amincit un peu la coque (2,99 mm pour 3)
    if os.environ.get("MORPHEUS_REMAILLAGE", "0").strip() not in ("1", "oui", "true"):
        return None
    try:
        import pyacvd
    except ImportError:
        return None
    import pyvista as pv
    if target_tris >= len(F):
        return V, F
    m = pv.PolyData(np.asarray(V, float), np.hstack([np.full((len(F), 1), 3), F]).ravel())
    cl = pyacvd.Clustering(m)
    cl.cluster(target_tris // 2 + 2)          # surface fermée : triangles ≈ 2 × sommets
    out = cl.create_mesh()
    P = np.asarray(out.points, float)
    Fu = out.faces.reshape(-1, 4)[:, 1:].astype(np.int64)
    _, cp = m.find_closest_cell(P, return_closest_point=True)
    P = np.asarray(cp, float)
    vol = lambda X, G: np.einsum("ij,ij->i", X[G[:, 0]], np.cross(X[G[:, 1]], X[G[:, 2]])).sum()
    if np.sign(vol(P, Fu)) != np.sign(vol(np.asarray(V, float), np.asarray(F))):
        Fu = Fu[:, ::-1].copy()               # même orientation que l'original
    log(f"  remaillage uniforme : {len(F):,} -> {len(Fu):,} triangles")
    return P, Fu


def decimate_closed(V, F, target_tris, log=print):
    """Réduction (remaillage uniforme si pyacvd est installé, sinon décimation) puis réparation :
    le résultat est toujours fermé et manifold."""
    r = remesh_uniform(V, F, target_tris, log=log)
    Vd, Fd = r if r is not None else decimate(V, F, target_tris, log=log)
    from .io_occ import edge_check
    Vd, Fd = np.asarray(Vd, float), np.asarray(Fd, np.int64)
    for _ in range(3):
        Vd, Fd, nshort = _collapse_short_edges(Vd, Fd)
        nb, nm = edge_check(Fd)
        if not (nb or nm):
            break
        Vd, Fd = repair_closed(Vd, Fd)
        Vd, Fd = _compact(Vd, Fd)
        log(f"  réparation après décimation : {nb} bord(s), {nm} non-manifold -> {edge_check(Fd)}")
    return Vd, Fd


def _collapse_short_edges(V, F, eps=1e-6):
    """Fusionne uniquement les extrémités des arêtes plus courtes que eps (OpenCascade refuse une arête
    plus courte que sa tolérance) et retire les triangles devenus dégénérés. Ne touche à rien d'autre."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    short = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1) < eps
    if not short.any():
        return V, F, 0
    parent = np.arange(len(V))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for a, b in e[short]:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    root = np.array([find(i) for i in range(len(V))])
    F2 = root[F]
    ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2])
    V3, F3 = _compact(V, F2[ok])
    return V3, F3, int(short.sum())
