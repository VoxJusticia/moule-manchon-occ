"""Génération du moule en CAO native (OpenCascade).

Portage en CAO native d'un outil web du même auteur : mêmes règles, mêmes valeurs par défaut.
Différences voulues :
  - épaisseur silicone et coque : vrai décalage à épaisseur variable (offset.py) ;
  - tout ce qui est prismatique est en vraies faces : plans, cylindres (trous, tube,
    drain), arcs (décalages 2D du logement et de l'anneau, congés plaque/cadre) ;
  - seules la peau du moignon et les surfaces qui la suivent restent à facettes.
Repère moule : X = normale au plan de joint (demi-moule A côté X > 0), Z monte,
Z = 0 au fond du support, origine XY = centroïde de la section de coupe.
"""
from __future__ import annotations

import os
import time

import numpy as np
import shapely
from shapely.geometry import Polygon, LineString, box as sbox
from shapely.ops import unary_union, polygonize
from scipy.spatial import ConvexHull

from . import occtools as O
from .io_occ import mesh_to_solid, edge_check, signed_volume
from .offset import offset_mesh, decimate, decimate_closed, point_mesh_distance
from .fillet_ls import organic_body

DEFAULTS = dict(
    zCut=None,            # hauteur de coupe (repère de travail, mm)
    baseH=30,             # hauteur du support sous la coupe
    ergAngles="-16, 142, -107", ergW=20, ergDepth=4.5, ergH=20, ergZ=5,  # ergots (angles repère moule, 0° = +X)
    ergClear=0.5,         # jeu ergot / poche (par face)
    ergFillet=0.1,        # congé du pied des ergots (arêtes restées vives)
    baseClear=0.3,        # jeu support / logement (par face)
    drainOn=1, drainD=19.35, drainDepth=5, drainAngle=75,  # rainure de drain sur le support
    liner=3,              # épaisseur silicone de base
    shell=3,              # épaisseur coque du moule
    ringExtra=5,          # paroi autour du support : dépasse la coque de tant (épaisseur = silicone + coque + ringExtra)
    partAngle=None,       # angle (°) de la normale au plan de joint, None = auto
    partOffset=0,         # décalage du plan de joint (mm)
    plateT=3,             # épaisseur plaque de joint (par demi-moule)
    frameWall=5, frameLip=10, frameGap=2, sideMargin=18, topMargin=20, bottomT=5,
    boltD=5, boltMode="pas", boltPitch=25, boltN=12, boltOffset=6.5, pinOn=0, pinD=3.4, pinInset=4,  # trous d angle : optionnels, désactivés par défaut
    filletIn=3,           # congés des angles rentrants (soumis à contrainte), dont coque / plaque
    filletOut=1,          # congés des arêtes externes (impression)
    tubeID=6.1, tubeOD=8.5, tubeExt=15, tubeFree=15, tubeSupport=1,  # tube d'injection
    tubeSupportW=None,    # largeur du renfort ; None = Ø extérieur du tube
    airOn=0, airZ=None, airD=4,  # trous d'air (diamètre réglable)
)


# =================================================================== maillage (numpy)
def clip_above(V, F, zc, T=None, snap=1e-3):
    """Partie z >= zc d'un maillage, avec interpolation du champ T. Les sommets à moins
    de `snap` du plan sont remontés à zc + snap (évite les triangles en lame de couteau)."""
    V = np.array(V, float)
    z = V[:, 2]
    m = np.abs(z - zc) < snap
    V[m, 2] = zc + snap
    up = V[:, 2] > zc
    n = up[F].sum(1)
    keep_tris = F[n == 3]
    out_V = [V]
    out_T = [None if T is None else np.asarray(T, float)]
    nv = len(V)
    ecache = {}
    newV, newT = [], []

    def cut(a, b):
        k = (a, b) if a < b else (b, a)
        r = ecache.get(k)
        if r is None:
            za, zb = V[a, 2], V[b, 2]
            t = (zc - za) / (zb - za)
            newV.append(V[a] + t * (V[b] - V[a]))
            newV[-1][2] = zc
            if T is not None:
                newT.append(T[a] * (1 - t) + T[b] * t)
            r = nv + len(newV) - 1
            ecache[k] = r
        return r

    tris = [keep_tris]
    extra = []
    for tri, cnt in zip(F[(n == 1) | (n == 2)], n[(n == 1) | (n == 2)]):
        u = up[tri]
        if cnt == 1:
            r = int(np.argmax(u))
        else:
            r = int(np.argmin(u))
        a, b, c = int(tri[r]), int(tri[(r + 1) % 3]), int(tri[(r + 2) % 3])
        ab, ac = cut(a, b), cut(a, c)
        if cnt == 1:
            extra.append((a, ab, ac))
        else:
            extra += [(ab, b, c), (ab, c, ac)]
    if extra:
        tris.append(np.array(extra, np.int64))
    Fo = np.vstack(tris)
    Vo = np.vstack([V] + ([np.array(newV)] if newV else []))
    To = None
    if T is not None:
        To = np.concatenate([np.asarray(T, float)] + ([np.array(newT)] if newT else []))
    used = np.unique(Fo)
    remap = -np.ones(len(Vo), np.int64)
    remap[used] = np.arange(len(used))
    return Vo[used], remap[Fo], (To[used] if To is not None else None)


def boundary_loops(F):
    """Boucles de bord orientées comme les triangles (arête a->b sans arête b->a)."""
    e = np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]])
    s = set(map(tuple, e))
    nxt = {}
    for a, b in e:
        if (b, a) not in s:
            nxt[int(a)] = int(b)
    loops, seen = [], set()
    for st in list(nxt):
        if st in seen:
            continue
        loop, v = [], st
        while v not in seen:
            seen.add(v)
            loop.append(v)
            v = nxt.get(v)
            if v is None:
                raise ValueError("bord ouvert non bouclé")
        loops.append(loop)
    return loops


def area2(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def slice_segments(V, F, axis, c):
    """Segments d'intersection d'un maillage avec le plan coord[axis] = c (2D : les deux autres axes).
    Un point par arête coupée : les segments voisins partagent exactement leurs extrémités."""
    other = [k for k in range(3) if k != axis]
    d = V[:, axis] - c
    d = np.where(np.abs(d) < 1e-9, 1e-9, d)          # aucun sommet exactement sur le plan
    pos = d > 0
    cross = pos[F].any(1) & ~pos[F].all(1)
    segs = []
    pts = {}

    def P(i, j):
        k = (i, j) if i < j else (j, i)
        q = pts.get(k)
        if q is None:
            t = d[k[0]] / (d[k[0]] - d[k[1]])
            q = tuple((V[k[0]] + t * (V[k[1]] - V[k[0]]))[other])
            pts[k] = q
        return q

    for tri in F[cross]:
        e = [(int(tri[k]), int(tri[(k + 1) % 3])) for k in range(3) if pos[tri[k]] != pos[tri[(k + 1) % 3]]]
        if len(e) == 2:
            segs.append([P(*e[0]), P(*e[1])])
    return segs


def segs_to_polys(segs, snap=1e-5):
    """Polygones fermés à partir de segments (extrémités recollées à `snap` près)."""
    if not segs:
        return Polygon()
    S = np.round(np.asarray(segs, float) / snap) * snap
    S = S[np.linalg.norm(S[:, 0] - S[:, 1], axis=1) > 0]
    lines = shapely.linestrings(S)
    polys = shapely.get_parts(shapely.polygonize(lines))
    if not len(polys):
        return Polygon()
    # anneaux imbriqués : différence symétrique (pair-impair)
    out = Polygon()
    for q in sorted(polys, key=lambda g: -g.area):
        out = out.symmetric_difference(q)
    return out


def cdt_cap(P2, idx, normal_down=True):
    """Triangulation contrainte d'un polygone (sommets d'indices idx, coordonnées P2) ;
    orientation vers -z (normal_down) ou +z."""
    poly = Polygon(P2)
    if not poly.is_valid:
        poly = poly.buffer(0)
    tris = shapely.constrained_delaunay_triangles(Polygon(P2))
    lut = {(round(x, 9), round(y, 9)): i for (x, y), i in zip(P2, idx)}
    out = []
    for t in shapely.get_parts(tris):
        c = np.array(t.exterior.coords)[:3]
        try:
            ii = [lut[(round(x, 9), round(y, 9))] for x, y in c]
        except KeyError:
            raise ValueError("triangulation du bouchon : point ajouté")
        a = area2(c)
        if (a > 0) == normal_down:
            ii = ii[::-1]
        out.append(ii)
    return np.array(out, np.int64)


# =================================================================== analyse
def section_info(V, F, zc):
    Vc, Fc, _ = clip_above(V, F, zc)
    loops = boundary_loops(Fc)
    if not loops:
        return None
    best = max(loops, key=lambda l: abs(area2(Vc[l, :2])))
    poly = Vc[best, :2]
    A = area2(poly)
    x, y = poly[:, 0], poly[:, 1]
    cr = x * np.roll(y, -1) - np.roll(x, -1) * y
    cx = np.sum((x + np.roll(x, -1)) * cr) / (6 * A)
    cy = np.sum((y + np.roll(y, -1)) * cr) / (6 * A)
    if A < 0:
        poly = poly[::-1]
    above = V[V[:, 2] > zc]
    lean = above[:, :2].mean(0) - [cx, cy] if len(above) else np.zeros(2)
    return dict(poly=poly, centroid=np.array([cx, cy]), area=abs(A), lean=lean,
                zmax=float(above[:, 2].max()) if len(above) else zc, nLoops=len(loops))


def auto_part_angle(info):
    lx, ly = info["lean"]
    if np.hypot(lx, ly) < 2:
        return 0.0
    return float(np.degrees(np.arctan2(ly, lx)) + 90)


class MoldFrame:
    def __init__(self, info, p):
        self.angle = p["partAngle"] if p["partAngle"] is not None else auto_part_angle(info)
        th = np.radians(self.angle)
        self.n = np.array([np.cos(th), np.sin(th)])
        self.t = np.array([-np.sin(th), np.cos(th)])
        self.c = info["centroid"]
        self.zb = p["zCut"] - p["baseH"]
        self.off = p["partOffset"]

    def fwd(self, Q):
        Q = np.atleast_2d(np.asarray(Q, float))
        d = Q[:, :2] - self.c
        return np.stack([d @ self.n - self.off, d @ self.t, Q[:, 2] - self.zb], axis=1)

    def bwd(self, Q):
        Q = np.atleast_2d(np.asarray(Q, float))
        u = Q[:, 0] + self.off
        xy = self.c + u[:, None] * self.n + Q[:, 1:2] * self.t
        return np.column_stack([xy, Q[:, 2] + self.zb])


def parse_angles(s):
    out = []
    for x in str(s or "").replace("−", "-").replace(";", ",").replace(" ", ",").split(","):
        try:
            out.append(float(x))
        except ValueError:
            pass
    return out


# =================================================================== ergots / drain
def ray_hit(poly, ang, o=(0.0, 0.0)):
    d = np.array([np.cos(ang), np.sin(ang)])
    best = None
    A = poly
    B = np.roll(poly, -1, axis=0)
    for a, b in zip(A, B):
        ex, ey = b - a
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-12:
            continue
        s = ((a[0] - o[0]) * ey - (a[1] - o[1]) * ex) / den
        u = ((a[0] - o[0]) * d[1] - (a[1] - o[1]) * d[0]) / den
        if s > 0 and 0 <= u <= 1 and (best is None or s > best[0]):
            best = (s, np.array(o) + s * d)
    if best is None:
        return None
    pt = best[1]
    mid = (A + B) / 2
    near = np.hypot(*(mid - pt).T) <= 8
    nx = np.sum(B[near, 1] - A[near, 1])
    ny = np.sum(-(B[near, 0] - A[near, 0]))
    ln = np.hypot(nx, ny) or 1
    nrm = np.array([nx, ny]) / ln
    if nrm @ d < 0:
        nrm = -nrm
    return pt, nrm


def ergot_feet(polyM, p, grow, o):
    """Empreintes 2D des ergots (repère moule) : point d'appui, normale, rectangle au sol."""
    out = []
    inward = 3
    for deg in parse_angles(p["ergAngles"]):
        h = ray_hit(polyM, np.radians(deg), o)
        if h is None:
            continue
        pt, nrm = h
        w, depth, hh = p["ergW"] + 2 * grow, p["ergDepth"] + grow + inward, p["ergH"] + 2 * grow
        rot = np.degrees(np.arctan2(nrm[1], nrm[0]))
        z0 = p["ergZ"] - grow
        c, s = np.cos(np.radians(rot)), np.sin(np.radians(rot))
        loc = np.array([[-inward, -w / 2], [depth - inward, -w / 2], [depth - inward, w / 2], [-inward, w / 2]])
        foot = loc @ np.array([[c, s], [-s, c]]) + pt
        out.append(dict(angle=deg, pt=pt, n=nrm, foot=foot, z0=z0, hh=hh, rot=rot, w=w, depth=depth, inward=inward))
    return out


def ergot_boxes(polyM, p, grow, o):
    out = ergot_feet(polyM, p, grow, o)
    for e in out:
        box = O.box(-e["inward"], e["depth"] - e["inward"], -e["w"] / 2, e["w"] / 2, 0, e["hh"])
        e["shape"] = O.transform(box, e["rot"], (e["pt"][0], e["pt"][1], e["z0"]))
    return out


def ergot_joint_check(polyM, p, o):
    """Ergots dont la poche (jeu compris, hors du logement du support) est coupée par le plan de
    joint (x = 0) : chaque demi-moule en reçoit une part, la plus petite peut n'être qu'une lame.
    Renvoie [(angle, part la plus petite en mm, empreinte)]."""
    sup = Polygon(polyM).buffer(p["baseClear"], quad_segs=32)
    out = []
    for e in ergot_feet(polyM, p, p["ergClear"], o):
        q = Polygon(e["foot"]).difference(sup)
        if q.is_empty:
            continue
        x0, _, x1, _ = q.bounds
        if x0 < 0 < x1:
            out.append((e["angle"], float(min(-x0, x1)), e["foot"]))
    return out


# =================================================================== construction
def build_mold(V, F, p, T=None, tubes=(), pas=0.5, faces_organiques=40000, surfaces="nurbs", log=print):
    """V, F : peau fermée (repère de travail, Z vers le haut) ; T : épaisseur silicone
    totale par sommet (None = liner) ; tubes : points d'injection (repère de travail).
    surfaces : "facettes" (surfaces organiques à facettes, congés par morphologie) ou "nurbs"
    (peau, cavité et coque en vraies B-splines, congés OpenCascade)."""
    t0 = time.time()
    from . import accel
    log(f"Calcul : {accel.describe()}")
    p = {**DEFAULTS, **{k: v for k, v in p.items() if v is not None or k in ("partAngle", "airZ")}}
    if p["zCut"] is None:
        raise ValueError("Hauteur de coupe zCut obligatoire")
    warn = []
    H = p["baseH"]
    log("Section de coupe…")
    info = section_info(V, F, p["zCut"])
    if info is None:
        raise ValueError("Aucune section à cette hauteur de coupe")
    Fr = MoldFrame(info, p)
    log(f"  angle du plan de joint : {Fr.angle:.3f}°, {info['nLoops']} contour(s) de coupe")
    VM = Fr.fwd(V)
    T = np.full(len(V), float(p["liner"])) if T is None else np.asarray(T, float)

    # ---- peau au-dessus de la coupe + support extrudé jusqu'au fond (une seule enveloppe, sans booléen)
    log("Peau au-dessus de la coupe + support…")
    Vt, Ft, Tt = clip_above(VM, F, H, T)
    loops = boundary_loops(Ft)
    main = max(loops, key=lambda l: abs(area2(Vt[l, :2])))
    islands = [l for l in loops if l is not main]
    if islands:
        warn.append(f"{len(islands)} petit(s) contour(s) supplémentaire(s) à la coupe, bouché(s) à plat")
    nT = len(Vt)
    L = np.array(main)
    Vb = Vt[L].copy()
    Vb[:, 2] = 0.0
    Vs = np.vstack([Vt, Vb])
    Ts = np.concatenate([Tt, Tt[L]])
    t_cut = float(Tt[L].max())        # silicone le plus épais au bord de coupe (zones comprises)
    bot = nT + np.arange(len(L))
    quads = [[int(L[(k + 1) % len(L)]), int(L[k]), int(bot[k]), int(bot[(k + 1) % len(L)])] for k in range(len(L))]
    bottom_poly = list(bot[::-1])
    island_polys = [list(l[::-1]) for l in islands]
    polyM = Vt[L, :2]
    if area2(polyM) < 0:
        polyM = polyM[::-1]
    # version triangulée (pour le décalage)
    tri_q = np.array([[q[0], q[1], q[2]] for q in quads] + [[q[0], q[2], q[3]] for q in quads], np.int64)
    caps = [cdt_cap(Vs[bot, :2], bot, normal_down=True)]
    for l in islands:
        caps.append(cdt_cap(Vt[l, :2], np.array(l), normal_down=True))
    Fs = np.vstack([Ft, tri_q] + caps)
    nb, nm = edge_check(Fs)
    if nb or nm or signed_volume(Vs, Fs) <= 0:
        raise ValueError(f"Enveloppe noyau incorrecte (bords {nb}, non-manifold {nm})")

    # ---- noyau : peau + support (faces planes), ergots (boîtes), drain (vrai cylindre)
    nurbs_info = {}
    integral = surfaces == "nurbs-integral"
    if integral:
        surfaces = "nurbs"
    if surfaces == "nurbs":
        from . import nurbs as N
        log("Surfaces NURBS : axe du moignon et peau…")
        try:
            ax = N.Axis(VM, F, H, log=log)
            f_skin, srf_skin, nurbs_info["peau"] = N.fit_mesh(VM, F, ax, H, log=log, label="peau")
            if nurbs_info["peau"]["ecart_max"] > 0.3:
                warn.append(f"peau NURBS : écart local de {nurbs_info['peau']['ecart_max']:.2f} mm au scan "
                            "(arête vive, ancien support ?) ; le mode facettes la reproduit exactement")
        except ValueError as e:
            warn.append(f"NURBS impossible ({e}) : surfaces à facettes")
            log(f"  {e} -> surfaces à facettes")
            surfaces = "facettes"
    log("Noyau : ergots et drain…")
    if surfaces == "nurbs":
        core0 = N.core_solid(srf_skin, H)
    else:
        core0 = mesh_to_solid(Vs, [list(f) for f in Ft] + quads + [bottom_poly] + island_polys)
    o = (-p["partOffset"], 0.0)
    ergs = ergot_boxes(polyM, p, 0, o)
    # congés externes des ergots, posés sur la boîte seule avant la fusion (rapide et sûr) ;
    # le pied de l'ergot reste vif : c'est une surface d'appui dans sa poche
    ergot_shapes = []
    for e in ergs:
        sh = e["shape"]
        if p["filletOut"] > 0:
            cls = O.classify_edges(sh)
            sh, _, _ = O.fillet(sh, cls["convex"], p["filletOut"], log, "ergot")
        ergot_shapes.append(sh)
    core = O.fuse([core0] + ergot_shapes)
    if p.get("ergFillet", 0) > 0 and ergs:
        # pied des ergots : arêtes rentrantes ergot / support, petit congé
        cls = O.classify_edges(core)
        sel = []
        for e_, m in cls["concave"]:
            for e in ergs:
                if e["z0"] - 0.01 <= m[2] <= e["z0"] + e["hh"] + 0.01 and                         Polygon(e["foot"]).buffer(0.5).contains(shapely.Point(m[0], m[1])):
                    sel.append((e_, m))
                    break
        core, _, _ = O.fillet(core, sel, p["ergFillet"], log, "pied des ergots")
    for ang, part, _ in ergot_joint_check(polyM, p, o):
        warn.append(f"ergot à {ang:g}° coupé par le plan de joint (part la plus petite {part:.1f} mm) : "
                    f"changer son angle pour qu'il soit d'un seul côté")
    core_liner = core      # le liner se calcule sans le drain : le drain doit rester un vide
    if p["drainOn"]:
        h = ray_hit(polyM, np.radians(p["drainAngle"]), o)
        if h:
            pt, nrm = h
            rd = p["drainD"] / 2
            c = pt + nrm * (rd - p["drainDepth"])
            core = O.cut(core, [O.cyl_z(c[0], c[1], -1, H + 2, rd)])
            for e in ergs:
                if np.hypot(*(e["pt"] - pt)) < rd + p["ergW"] / 2:
                    warn.append("le drain touche un ergot")

    # ---- cavité et coque : vrai décalage (un seul champ pour les deux)
    log("Cavité et coque : décalage réel…")
    rin, rout = p["filletIn"], p["filletOut"]
    meshes, fld = offset_mesh(Vs, Fs, Ts, h=pas, log=log, extra=[0.0, p["shell"]],
                              band_extra=2 * rin + 2 * rout + 2, return_field=True)
    (Vc, Fc), (Vo, Fo) = meshes
    lev_S = fld["levels"][1]
    top = Vt[:, 2] > H + 1e-6
    shell_shift = 0.0
    Vc_raw, Fc_raw = Vc, Fc
    if surfaces == "nurbs":
        log("Surfaces NURBS : cavité" + (" et coque…" if integral else "…"))
        try:
            f_cav, _, nurbs_info["cavite"] = N.fit_mesh(Vc, Fc, ax, H, log=log, label="cavité")
            if integral:
                f_out, _, nurbs_info["coque"] = N.fit_mesh(Vo, Fo, ax, H - 0.01, log=log, label="coque")
        except ValueError as e:
            raise ValueError(f"NURBS de la cavité ou de la coque impossible : {e} (relancer en surfaces à facettes)")
        # garantie : silicone >= consigne en tout point, depuis la peau imprimée (NURBS) et la peau
        # scannée, dès la coupe
        from scipy.spatial import cKDTree
        Pk = N.dense(f_skin, 360, 300).reshape(-1, 3)
        Pk = Pk[Pk[:, 2] > H + 1e-6]
        need_k = Tt[cKDTree(Vt).query(Pk)[1]]
        sc = Vt[:, 2] > H + 1e-6
        f_cav, m_sil = N.guarantee_gap(np.vstack([Pk, Vt[sc]]), f_cav, ax, np.r_[need_k, Tt[sc]], log=log,
                                       label="cavité")
        cav = N.capped_solid(f_cav.to_occ(), H)
        Gc, Tc_ = N.dense_mesh(f_cav)
        th_cav = point_mesh_distance(Vt[top], Gc, Tc_) - Tt[top]
        Vc, Fc = N.dense_mesh(f_cav, 360, 300)            # pour les coupes (trou d'air, mesures)
        if integral:
            Pc_ = N.dense(f_cav, 360, 300).reshape(-1, 3)
            Pc_ = Pc_[Pc_[:, 2] > H + 1]
            f_out, m_shell = N.guarantee_gap(Pc_, f_out, ax, p["shell"], log=log, label="coque")
            outer_n = N.capped_solid(f_out.to_occ(), H - 0.01)
            Vo_c, Fo_c = N.dense_mesh(f_out, 240, 200)    # encombrement et silhouette
            th_shell_n = p["shell"] + m_shell
        else:
            Vo_c, Fo_c, _ = clip_above(Vo, Fo, H - 0.01)
            # la cavité NURBS (ajustée puis repoussée) peut dépasser la cavité brute de quelques
            # centièmes : l'extérieur de la coque est décalé d'autant pour garder l'épaisseur de coque
            Pn = N.dense(f_cav, 360, 300).reshape(-1, 3)
            Pn = Pn[Pn[:, 2] > H + 0.05]
            shell_shift = float(point_mesh_distance(Pn, *N.subdivide_all(Vc_raw, Fc_raw, 1.0)).max())
            log(f"  coque décalée de {shell_shift:.3f} mm (écart cavité NURBS / cavité brute)")
    else:
        Vc, Fc = decimate_closed(Vc, Fc, faces_organiques, log=log)
        th_cav = point_mesh_distance(Vt[top], Vc, Fc) - Tt[top]
        cav = _clipped_solid(Vc, Fc, H)
        Vo_c, Fo_c, _ = clip_above(Vo, Fo, H - 0.01)   # coque brute : encombrement et silhouette
    cavTop = float(Vc[:, 2].max())

    # ---- logement du support, poches d'ergots (démoulage), anneau (profil 2D exact)
    log("Logement du support, poches, anneau…")
    sec_face = O.poly_face(polyM)
    opening = O.extrude(O.offset_face(sec_face, p["baseClear"]), -1, H + 1)
    raw = ergot_boxes(polyM, p, p["ergClear"], o)
    Lsw = 400
    pockets = []
    for e in raw:
        for sgn in (-1, 1):     # balayage vers le plan de joint, côté de chaque demi-moule
            pts = np.vstack([e["foot"], e["foot"] + [sgn * Lsw, 0]])
            hull = Polygon(pts[ConvexHull(pts).vertices])
            keep = sbox(0, -1e4, 1e4, 1e4) if sgn < 0 else sbox(-1e4, -1e4, 0, 1e4)
            q = hull.intersection(keep)
            if q.area > 1e-6:
                pockets.append(O.extrude(O.poly_face(np.array(q.exterior.coords)[:-1]), e["z0"], e["z0"] + e["hh"]))
    # paroi autour du support : plus épaisse que la coque pour l'impression ; elle dépasse la coque
    # (silicone au bord de coupe + coque) de ringExtra
    ring_t = p["baseClear"] + t_cut + p["shell"] + p["ringExtra"]
    ring_poly = unary_union([Polygon(polyM).buffer(ring_t, quad_segs=64)]
                            + [Polygon(e["foot"]).buffer(p["shell"], quad_segs=64) for e in raw])
    if ring_poly.geom_type != "Polygon":
        ring_poly = max(shapely.get_parts(ring_poly), key=lambda g: g.area)
    ring_z1 = H + 0.3
    rx0, ry0, rx1, ry1 = ring_poly.bounds

    # ---- encombrement (coque + anneau)
    lo3 = np.minimum(Vo_c.min(0), [rx0, ry0, 0.0])
    hi3 = np.maximum(Vo_c.max(0), [rx1, ry1, ring_z1])
    Umax = max(abs(lo3[0]), abs(hi3[0])) + p["frameGap"]

    # ---- tubes d'injection + renfort à 45° (arrêté tubeFree avant le bout) : pièce à part,
    # arrondie seule (rentrants rin, externes rout), alésée, bord d'alésage arrondi
    tube_solids, bores, sil_extra = [], [], []
    for tb in tubes or []:
        q = Fr.fwd(tb)[0]
        s = 1 if q[0] >= 0 else -1
        xEnd = s * (Umax + p["tubeExt"])
        ln = abs(xEnd - q[0])
        x0 = min(q[0], xEnd)
        parts_t = [O.cyl_x(x0, ln, q[1], q[2], p["tubeOD"] / 2)]
        sil_extra.append(shapely.Point(q[1], q[2]).buffer(p["tubeOD"] / 2, quad_segs=32))
        if p["tubeSupport"]:
            xg = xEnd - s * p["tubeFree"]
            run = (xg - q[0]) * s
            if run > 1:
                # renfort de la largeur du tube (par défaut) : ses flancs sont tangents au cylindre,
                # il n'y a donc pas d'angle rentrant à arrondir entre les deux
                w = p["tubeSupportW"] or p["tubeOD"]
                tri = [(q[0], q[2]), (xg, q[2]), (q[0], q[2] - run)]
                parts_t.append(O.extrude(O.poly_face(tri, plane="xz", c=0.0), q[1] - w / 2, q[1] + w / 2, axis="y"))
                sil_extra.append(sbox(q[1] - w / 2, q[2] - run, q[1] + w / 2, q[2]))
        tsh = O.fuse(parts_t, unify=True)
        tsh = _fillet_all(tsh, rin, rout, log, "tube")
        bore = O.cyl_x(x0 - 1, ln + 2, q[1], q[2], p["tubeID"] / 2)
        tsh = O.cut(tsh, [bore])
        if rout > 0:   # bord d'alésage côté extérieur
            cls = O.classify_edges(tsh)
            sel = [(e, m) for e, m in cls["convex"] if abs(abs(m[0]) - abs(xEnd)) < 1e-3]
            tsh, _, _ = O.fillet(tsh, sel, rout, log, "bord de l'alésage du tube")
        tube_solids.append(tsh)
        bores.append(bore)

    # ---- vis : contour décalé de la SILHOUETTE (vue selon X) de tout ce qui dépasse de la
    # plaque, pour qu'aucun trou ne morde sur une paroi ; perçage traversant les deux plaques
    log("Silhouette et placement des vis…")
    outline = unary_union([_silhouette_x(Vo_c, Fo_c), sbox(ry0, 0, ry1, ring_z1)] + sil_extra)
    off = outline.buffer(p["boltOffset"] + p["boltD"] / 2, quad_segs=32)
    r = p["boltD"] / 2 + 1.5
    oy0, _, oy1, _ = off.bounds
    Y0 = min(lo3[1] - p["sideMargin"], oy0 - r - p["frameLip"])
    Y1 = max(hi3[1] + p["sideMargin"], oy1 + r + p["frameLip"])
    Ztop = hi3[2] + p["topMargin"]
    zmin_b = p["bottomT"] + rin + r           # au-dessus du congé plaque / fond

    pins = []
    if p["pinOn"]:
        for sy in (-1, 1):
            for sz in (0, 1):
                iy = p["frameLip"] + p["pinD"] / 2 + 1.5
                pins.append((Y1 - iy if sy > 0 else Y0 + iy,
                             Ztop - p["pinInset"] - p["pinD"] / 2 if sz else p["bottomT"] + rin + p["pinD"] / 2 + 1 + rout))
    pins = np.array(pins).reshape(-1, 2)

    def valid(y, z):
        if pins.size and np.min(np.hypot(pins[:, 0] - y, pins[:, 1] - z)) < r + p["pinD"] / 2:
            return False          # vis trop proche d'un trou d'angle
        return (z > zmin_b and z < Ztop - r and y >= Y0 + p["frameLip"] + r - 1e-6
                and y <= Y1 - p["frameLip"] - r + 1e-6)
    samples = []
    for g in shapely.get_parts(off):
        for ringc in [g.exterior] + list(g.interiors):
            C = np.array(ringc.coords)
            for A_, B_ in zip(C[:-1], C[1:]):
                seg = float(np.hypot(*(B_ - A_)))
                n = max(1, int(np.ceil(seg / 0.5)))
                for k in range(n):
                    y, z = A_ + (k / n) * (B_ - A_)
                    if valid(y, z):
                        samples.append((y, z, seg / n))
    total = sum(s[2] for s in samples)
    nB = int(round(p["boltN"])) if p["boltMode"] == "nombre" else (max(1, round(total / p["boltPitch"])) if p["boltPitch"] > 0 else 0)
    bolts = []
    if nB > 0 and total > 0:
        step = total / nB
        acc, nxt = 0.0, step / 2
        for y, z, dl in samples:
            acc += dl
            if acc >= nxt and len(bolts) < nB:
                bolts.append((y, z))
                nxt += step
    holes = [O.cyl_x(-p["plateT"] - 1, 2 * p["plateT"] + 2, y, z, p["boltD"] / 2) for y, z in bolts]
    for y, z in pins:
        holes.append(O.cyl_x(-p["plateT"] - 1, 2 * p["plateT"] + 2, y, z, p["pinD"] / 2))
    airZ, air = None, []
    if p["airOn"]:
        az = p["airZ"] if p["airZ"] is not None else (H + cavTop) / 2
        cs = segs_to_polys([np.array(sg) for sg in slice_segments(Vc, Fc, 2, az)])  # (x, y)
        if cs.area > 1:
            _, cy0, _, cy1 = cs.bounds
            yc = (cy0 + cy1) / 2
            air.append(O.cyl_x(-2 * Umax - p["tubeExt"], 4 * Umax + 2 * p["tubeExt"], yc, az, p["airD"] / 2))
            airZ = az
        else:
            warn.append(f"trou d'air : pas de cavité à {az:.0f} mm")

    # ---- cadre en C + plaque de joint + fond : boîtes, congés OpenCascade
    log("Cadre, plaque de joint, fond (congés)…")
    rects = [sbox(-p["plateT"], Y0, p["plateT"], Y1)]
    for s in (-1, 1):
        yw0 = Y1 - p["frameWall"] if s > 0 else Y0
        yl0 = Y1 - p["frameLip"] if s > 0 else Y0
        rects.append(sbox(-Umax, yw0, Umax, yw0 + p["frameWall"]))
        for u in (-1, 1):
            x0, x1 = (Umax - p["frameWall"], Umax) if u > 0 else (-Umax, -Umax + p["frameWall"])
            rects.append(sbox(x0, yl0, x1, yl0 + p["frameLip"]))
    prof = shapely.orient_polygons(unary_union(rects).simplify(0), exterior_cw=False)
    P2 = np.array(prof.exterior.coords)[:-1]
    frame = O.extrude(O.poly_face(P2), 0, Ztop)
    P = O.fuse([frame, O.box(-Umax, Umax, Y0, Y1, 0, p["bottomT"])], unify=True)
    P = _fillet_all(P, rin, rout, log, "cadre")
    # trous de vis et d'angle, puis arrondi de leurs bords (cercles sur les faces de la plaque)
    P = O.cut(P, holes)
    if rout > 0 and holes:
        cls = O.classify_edges(P)
        sel = [(e, m) for e, m in cls["convex"] if abs(abs(m[0]) - p["plateT"]) < 1e-3]
        P, ok, bad = O.fillet(P, sel, rout, log, "bords des trous de vis")
    Pq = O.fuse([P] + tube_solids) if tube_solids else P

    if surfaces == "nurbs" and integral:
        del fld
        return _assemble_nurbs(locals(), log)

    # ---- partie organique : coque + anneau, congés par morphologie dans la grille
    log(f"Coque + anneau : congés {rin} mm (rentrants) / {rout} mm (externes)…")
    Vq, Fq = O.to_mesh(Pq, 0.02)
    dbg = os.environ.get("MORPHEUS_DEBUG")
    if dbg:   # entrées de l'étape organique et des booléens, pour la rejouer seule
        os.makedirs(dbg, exist_ok=True)
        np.savez(os.path.join(dbg, "organique.npz"), phi=fld["phi"], lo=fld["lo"], h=fld["h"], big=fld["big"],
                 lev_S=lev_S, zclip=H - 0.01, ring=shapely.to_wkb(ring_poly), ring_z1=ring_z1, Vq=Vq, Fq=Fq,
                 rin=rin, rout=rout, Vc=Vc, Fc=Fc, H=H)
        for nm, sh in dict(cav=cav, opening=opening, Pq=Pq,
                           tools_outer=O.compound([cav, opening] + pockets + bores + air),
                           tools_P=O.compound([cav, opening] + pockets)).items():
            O.save_brep(sh, os.path.join(dbg, nm + ".brep"))
    Vo2, Fo2 = organic_body(fld, lev_S + shell_shift, H - 0.01, ring_poly, ring_z1, Vq, Fq, rin, rout,
                            ring_z0=p["bottomT"] / 2, log=log)
    del fld
    Vo2_raw, Fo2_raw = Vo2, Fo2
    Vo2, Fo2 = decimate_closed(Vo2, Fo2, faces_organiques, log=log)
    outer = mesh_to_solid(Vo2, Fo2)
    if dbg:
        np.savez(os.path.join(dbg, "coque.npz"), V=Vo2, F=Fo2)
    # épaisseur de coque mesurée hors de la zone recouverte par la plaque de joint
    vis = (Vc[:, 2] > H + rin + 1) & (np.abs(Vc[:, 0]) > p["plateT"] + rin + 1)
    th_shell = point_mesh_distance(Vc[vis], Vo2, Fo2)

    # ---- assemblage, avec stratégies de repli (le résultat des booléens OpenCascade sur des faces à
    # facettes dépend parfois de coïncidences numériques)
    tools_o = [cav, opening] + pockets + bores + air
    tools_p = [cav, opening] + pockets

    def strat_a(outer_):
        log("Coque : cavité, logement, poches, tube, air…")
        oc = O.cut(outer_, tools_o, checked=True)
        _check(oc, "coque percée")
        log("Cadre : cavité, logement, poches…")
        pc = O.cut(Pq, tools_p, checked=True)
        _check(pc, "cadre percé")
        log("Assemblage du moule…")
        return O.fuse([oc, pc], checked=True)

    def strat_b(outer_):
        log("Assemblage (repli) : fusion coque + cadre, puis perçages…")
        return O.cut(O.fuse([outer_, Pq], checked=True), tools_o, checked=True)

    def strat_c(k):
        def run(_outer):
            n2 = int(faces_organiques * k)
            log(f"Assemblage (repli) : coque réduite à {n2} faces…")
            V3, F3 = decimate_closed(Vo2_raw, Fo2_raw, n2, log=log)
            return strat_a(mesh_to_solid(V3, F3))
        return run

    mold, last = None, None
    # des plus rapides aux plus lentes
    for strat in (strat_a, strat_c(0.9), strat_c(1.15), strat_b):
        try:
            mold = strat(outer)
            _check(mold, "assemblage")
            mold = _single(mold, "assemblage")
            break
        except RuntimeError as e:
            last = e
            log(f"  échec : {e}")
            warn.append(f"assemblage : repli après « {e} »")
            mold = None
    if mold is None:
        raise last
    log("Séparation des deux demi-moules…")
    A = O.common(mold, O.half_space_x(+1), checked=True)
    B = O.common(mold, O.half_space_x(-1), checked=True)
    _check(A, "demi-moule A")
    _check(B, "demi-moule B")
    A = _single(A, "demi-moule A", warn)
    B = _single(B, "demi-moule B", warn)
    log("Volume de silicone…")
    # liner (pièce en silicone) = moignon épaissi (cavité) - moignon d'origine (noyau)
    liner = O.cut(cav, [core_liner], checked=True)
    _check(liner, "liner")
    liner = _single(liner, "liner", warn)
    silicone = O.volume(liner)

    stats = dict(
        angle_joint_deg=Fr.angle, Umax=Umax, Y0=Y0, Y1=Y1, Ztop=Ztop,
        dimensions_mm=[2 * Umax, Y1 - Y0, Ztop], vis=len(bolts), airZ=airZ, airD=p["airD"] if airZ else None,
        cavTop=cavTop, silicone_cm3=silicone / 1000, avertissements=warn,
        conges=dict(rentrants_mm=rin, externes_mm=rout),
        epaisseur_silicone_ecart=dict(min=float(th_cav.min()), mediane=float(np.median(th_cav)),
                                      pct_ok=float(100 * (th_cav >= 0).mean())),
        coque_min_mm=float(th_shell.min()),
        surfaces=surfaces, nurbs=nurbs_info or None,
        duree_s=round(time.time() - t0, 1),
    )
    return dict(core=core, halfA=A, halfB=B, cavity=cav, liner=liner, stats=stats, frame=Fr)


def _assemble_nurbs(v, log):
    """Fin de la construction en mode NURBS : anneau B-spline, union, congés OpenCascade,
    perçages, séparation des demi-moules."""
    p, H, rin, rout = v["p"], v["H"], v["rin"], v["rout"]
    ring_poly, ring_z1 = v["ring_poly"], v["ring_z1"]
    cav, core, outer_n, Pq = v["cav"], v["core"], v["outer_n"], v["Pq"]
    log("Anneau du logement (profil B-spline, angles rentrants arrondis)…")
    reg = ring_poly.buffer(rin, quad_segs=64).buffer(-rin, quad_segs=64) if rin > 0 else ring_poly
    if reg.geom_type != "Polygon":
        reg = max(shapely.get_parts(reg), key=lambda g: g.area)
    ring_face, dev = O.spline_face(np.array(reg.exterior.segmentize(0.3).coords)[:-1])
    ring = O.extrude(ring_face, p["bottomT"] / 2, ring_z1)   # bas dans le fond plein : pas de face confondue
    log("Union coque + anneau + cadre…")
    body = O.fuse([outer_n, ring, Pq], checked=True)
    nfil = {}
    near = O.compound([outer_n, ring])

    def on_organic(m):
        return O.dist_to_shape(near, m) < 1e-4
    for kind, r_, lab in (("concave", rin, "rentrants"), ("convex", rout, "externes")):
        if r_ <= 0:
            continue
        log(f"Congés {lab} {r_} mm coque / anneau / cadre…")
        cls = O.classify_edges(body)
        sel = [(e, m) for e, m in cls[kind] if on_organic(m)]
        body, ok, bad = O.fillet(body, sel, r_, log, f"congés {lab}")
        nfil[lab] = dict(ok=ok, refuses=bad, demandes=len(sel))
    log("Perçages : cavité, logement, poches, tube, air…")
    mold = O.cut(body, [cav, v["opening"]] + v["pockets"] + v["bores"] + v["air"], checked=True)
    _check(mold, "assemblage")
    mold = _single(mold, "assemblage")
    log("Séparation des deux demi-moules…")
    A = O.common(mold, O.half_space_x(+1), checked=True)
    B = O.common(mold, O.half_space_x(-1), checked=True)
    _check(A, "demi-moule A")
    _check(B, "demi-moule B")
    A = _single(A, "demi-moule A", v["warn"])
    B = _single(B, "demi-moule B", v["warn"])
    log("Volume de silicone…")
    # liner (pièce en silicone) = moignon épaissi (cavité) - moignon d'origine (noyau)
    liner = O.cut(cav, [v["core_liner"]], checked=True)
    _check(liner, "liner")
    liner = _single(liner, "liner", v["warn"])
    silicone = O.volume(liner)
    th_cav = v["th_cav"]
    stats = dict(
        angle_joint_deg=v["Fr"].angle, Umax=v["Umax"], Y0=v["Y0"], Y1=v["Y1"], Ztop=v["Ztop"],
        dimensions_mm=[2 * v["Umax"], v["Y1"] - v["Y0"], v["Ztop"]], vis=len(v["bolts"]), airZ=v["airZ"],
        airD=p["airD"] if v["airZ"] else None, cavTop=v["cavTop"], silicone_cm3=silicone / 1000,
        avertissements=v["warn"], conges=dict(rentrants_mm=rin, externes_mm=rout, detail=nfil),
        epaisseur_silicone_ecart=dict(min=float(th_cav.min()), mediane=float(np.median(th_cav)),
                                      pct_ok=float(100 * (th_cav >= 0).mean())),
        coque_min_mm=float(v["th_shell_n"]), surfaces="nurbs-integral", nurbs=v["nurbs_info"],
        anneau_ecart_bspline_mm=float(dev),
        duree_s=round(time.time() - v["t0"], 1),
    )
    return dict(core=core, halfA=A, halfB=B, cavity=cav, liner=liner, stats=stats, frame=v["Fr"])


def _single(sh, label, warn=None, min_vol=1.0):
    """Une pièce doit être un seul solide : les éclats de moins de min_vol mm³ (résidus numériques des
    booléens) sont retirés ; s'il reste plusieurs vrais morceaux, c'est un échec."""
    sol = O.solids(sh)
    big = [x for x in sol if O.volume(x) > min_vol]
    if len(big) != 1:
        raise RuntimeError(f"{label} : {len(big)} morceaux séparés au lieu d'un seul solide")
    if len(sol) > 1 and warn is not None:
        warn.append(f"{label} : {len(sol) - 1} éclat(s) de moins de {min_vol} mm³ retiré(s)")
    return big[0]


def _check(sh, label):
    """Arrêt net si un booléen a rendu une forme vide ou invalide."""
    sol = O.solids(sh)
    if not sol or O.volume(sh) <= 0:
        raise RuntimeError(f"{label} : résultat vide (échec d'un booléen OpenCascade)")
    if not O.is_valid(sh):
        raise RuntimeError(f"{label} : solide invalide (échec d'un booléen OpenCascade)")


def _fillet_all(sh, rin, rout, log, label):
    """Congés d'une pièce paramétrique : angles rentrants rin, puis arêtes externes rout."""
    if rin > 0:
        cls = O.classify_edges(sh)
        sh, _, _ = O.fillet(sh, cls["concave"], rin, log, f"{label} (rentrants)")
    if rout > 0:
        cls = O.classify_edges(sh)
        sh, _, _ = O.fillet(sh, cls["convex"], rout, log, f"{label} (externes)")
    return sh


class _MeshDist:
    def __init__(self, V, F):
        self.V, self.F = V, F

    def dist(self, m):
        return float(point_mesh_distance(np.atleast_2d(m), self.V, self.F)[0])


def _silhouette_x(V, F):
    """Silhouette d'un maillage fermé vu selon X : union des projections (y, z) des triangles."""
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    nx = np.cross(b - a, c - a)[:, 0]
    sel = nx > 1e-9                      # faces vues de +X (leur projection couvre la silhouette)
    tri = np.stack([a[sel][:, 1:], b[sel][:, 1:], c[sel][:, 1:]], axis=1)
    polys = shapely.polygons(tri)
    return shapely.union_all(polys, grid_size=1e-6).buffer(0)


def _clipped_solid(V, F, zc):
    from .io_occ import weld
    Vc, Fc, _ = clip_above(V, F, zc)
    Vc, Fc = weld(Vc, Fc, tol=1e-4)      # points de coupe quasi confondus -> un seul sommet
    nb, nm = edge_check(Fc)
    if nm:
        raise ValueError(f"coupe à z={zc:.2f} : {nm} arêtes non-manifold")
    polys = [list(f) for f in Fc]
    for l in boundary_loops(Fc):
        polys.append(list(l[::-1]))     # bouchon plan : une seule vraie face plane
    return mesh_to_solid(Vc, polys)


def _section_x0(shape):
    """Section d'un solide par le plan X = 0, en polygones (y, z)."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GCPnts import GCPnts_QuasiUniformDeflection
    sec = BRepAlgoAPI_Section(shape, gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)), False)
    sec.ComputePCurveOn1(False)
    sec.Approximation(False)
    sec.Build()
    segs = []
    ex = TopExp_Explorer(sec.Shape(), TopAbs_EDGE)
    while ex.More():
        c = BRepAdaptor_Curve(TopoDS.Edge(ex.Current()))
        d = GCPnts_QuasiUniformDeflection(c, 0.01)
        pts = [d.Value(i) for i in range(1, d.NbPoints() + 1)]
        pts = [(q.Y(), q.Z()) for q in pts]
        segs += [[pts[i], pts[i + 1]] for i in range(len(pts) - 1)]
        ex.Next()
    return segs_to_polys(segs)
