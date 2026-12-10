"""Zones d'épaisseur sur la peau (portage de l'outil web d'origine).

Une zone = une courbe fermée géodésique passant par des points cliqués ; elle
découpe la surface en régions ; on choisit la ou les régions à épaissir.
Épaisseur pleine dans toute la région choisie (jamais réduite), transition
smootherstep (C2) vers la base, à l'EXTÉRIEUR de la zone.
"""
from __future__ import annotations

import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra, connected_components
from scipy.spatial import cKDTree


def build_graph(V, F):
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    e = np.unique(np.sort(e, axis=1), axis=0)
    w = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
    n = len(V)
    G = coo_matrix((np.r_[w, w], (np.r_[e[:, 0], e[:, 1]], np.r_[e[:, 1], e[:, 0]])), shape=(n, n)).tocsr()
    return G


def nearest_vertices(V, pts):
    return cKDTree(V).query(np.asarray(pts, float))[1]


def _tour(D):
    """Ordre de visite le plus court (boucle fermée) : plus proche voisin depuis chaque départ, puis 2-opt
    (supprime les croisements). Exact par énumération jusqu'à 8 points."""
    n = len(D)
    if n <= 3:
        return list(range(n))

    def length(t):
        return sum(D[t[k], t[(k + 1) % n]] for k in range(n))

    if n <= 8:
        from itertools import permutations
        return [0] + list(min(permutations(range(1, n)), key=lambda q: length((0,) + q)))
    best = None
    for s0 in range(n):
        t, left = [s0], set(range(n)) - {s0}
        while left:
            j = min(left, key=lambda c: D[t[-1], c])
            t.append(j)
            left.remove(j)
        improved = True
        while improved:
            improved = False
            for i in range(n - 1):
                for j in range(i + 2, n if i else n - 1):
                    a, b, c, d = t[i], t[i + 1], t[j], t[(j + 1) % n]
                    if D[a, c] + D[b, d] < D[a, b] + D[c, d] - 1e-9:
                        t[i + 1:j + 1] = t[i + 1:j + 1][::-1]
                        improved = True
        if best is None or length(t) < length(best):
            best = t
    return best


def order_points(G, idx):
    """Ordre des points du contour : chaque point relié à ses plus proches (distance sur la peau),
    pas dans l'ordre des clics. Renvoie (ordre, matrice des prédécesseurs)."""
    idx = np.asarray(idx, np.int64)
    D_all, pred = dijkstra(G, indices=idx, return_predecessors=True)
    D = D_all[:, idx]
    if not np.all(np.isfinite(D)):
        raise ValueError("Points de zone non reliés sur la surface")
    return _tour(D), pred


def closed_path(G, idx, ordre=True):
    """Chemin fermé (plus courts chemins sur les arêtes) passant par les sommets idx, reliés au plus proche
    (ordre=True) ou dans l'ordre donné."""
    idx = np.asarray(idx, np.int64)
    if ordre:
        t, pred = order_points(G, idx)
    else:
        _, pred = dijkstra(G, indices=idx, return_predecessors=True)
        t = list(range(len(idx)))
    out = []
    for k in range(len(t)):
        ia, ib = t[k], t[(k + 1) % len(t)]
        a, b = int(idx[ia]), int(idx[ib])
        if pred[ia, b] < 0 and a != b:
            raise ValueError("Points de zone non reliés sur la surface")
        q = [b]
        while q[-1] != a:
            q.append(pred[ia, q[-1]])
        out.extend(q[::-1][:-1])
    return np.array(out, np.int64)


def regions(G, barrier):
    """Régions séparées par la barrière ; les petites régions sont rattachées à la barrière."""
    n = G.shape[0]
    keep = ~barrier
    sub = G[keep][:, keep]
    nc, lab_sub = connected_components(sub, directed=False)
    lab = -np.ones(n, np.int64)
    lab[keep] = lab_sub
    sizes = np.bincount(lab_sub, minlength=nc)
    min_n = max(20, 0.002 * n)
    small = keep.copy()
    small[keep] = sizes[lab_sub] < min_n
    barrier = barrier | small
    lab[small] = -1
    return lab, sizes, barrier


def dist_from(G, barrier):
    src = np.where(barrier)[0]
    return dijkstra(G, indices=src, min_only=True)


def auto_falloff(thick, base):
    """Largeur de transition auto : pente 1:10 (Δ épaisseur × 10), au moins 15 mm."""
    return max(15.0, 10.0 * abs(thick - base))


def smootherstep_down(s):
    s = np.clip(s, 0.0, 1.0)
    return 1.0 - s * s * s * (s * (6 * s - 15) + 10)


def thickness_field(V, F, base, zones, G=None, log=print):
    """Épaisseur par sommet.

    zones : liste de dict {points: [[x,y,z],...], thick: mm, falloff: mm|0 (auto),
            select: "haut"|"bas"|[[x,y,z] point dans la région à épaissir], ...}
    Renvoie (T, infos) ; infos[i] contient in_zone (bool par sommet) et dist (mm).
    """
    T = np.full(len(V), float(base))
    infos = []
    if not zones:
        return T, infos
    G = build_graph(V, F) if G is None else G
    for z in zones:
        idx = nearest_vertices(V, z["points"])
        path = closed_path(G, idx)
        barrier = np.zeros(len(V), bool)
        barrier[path] = True
        lab, sizes, barrier = regions(G, barrier)
        sel = z.get("select", "haut")
        if isinstance(sel, str):
            cand = np.where(lab >= 0)[0]
            k = cand[np.argmax(V[cand, 2])] if sel == "haut" else cand[np.argmin(V[cand, 2])]
            chosen = {int(lab[k])}
        else:
            ids = nearest_vertices(V, sel)
            chosen = {int(lab[i]) for i in np.atleast_1d(ids) if lab[i] >= 0}
        in_zone = np.isin(lab, list(chosen)) | barrier
        d = dist_from(G, barrier)
        target = float(z["thick"])
        fall = z.get("falloff") or auto_falloff(target, base)
        v = np.where(in_zone, target, base + (target - base) * smootherstep_down(d / fall))
        T = np.maximum(T, v)
        infos.append({"in_zone": in_zone, "dist": d, "thick": target, "falloff": fall,
                      "regions": sizes.tolist()})
        log(f"  zone {len(infos)} : {target} mm, transition {fall:.1f} mm, "
            f"{int(in_zone.sum())} sommets dans la zone")
    return T, infos
