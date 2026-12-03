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


def closed_path(G, idx):
    """Chemin fermé (plus courts chemins sur les arêtes) passant par les sommets idx."""
    out = []
    for k in range(len(idx)):
        a, b = int(idx[k]), int(idx[(k + 1) % len(idx)])
        _, pred = dijkstra(G, indices=a, return_predecessors=True)
        if pred[b] < 0 and a != b:
            raise ValueError("Points de zone non reliés sur la surface")
        p = [b]
        while p[-1] != a:
            p.append(pred[p[-1]])
        out.extend(p[::-1][:-1])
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
