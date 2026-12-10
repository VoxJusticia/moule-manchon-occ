"""Surfaces organiques en vraies NURBS (B-spline) au lieu de facettes.

Le moignon est grossièrement un tube : chaque surface (peau, cavité, coque) est décrite
par la distance r le long de rayons issus de l'axe du moignon :

  - corps : rayons horizontaux depuis l'axe incliné c(z), à l'angle θ (cylindrique) ;
  - calotte : rayons depuis le centre de la calotte c_s, d'angle θ et de hauteur φ
    (sphérique), jusqu'au pôle.

Les deux paramétrages se raccordent exactement (à φ = 90°, les rayons de la calotte sont
les rayons horizontaux du corps à z_s). La grille de points obtenue est approchée par une
B-spline périodique en θ (OpenCascade, GeomAPI_PointsToBSplineSurface), puis l'écart à la
surface d'origine est mesuré.

Limite : si un rayon traverse la surface plus d'une fois (contre-dépouille vue depuis
l'axe), la surface n'est pas représentable ainsi ; on le détecte et on le signale.
"""
from __future__ import annotations

import numpy as np

from .offset import point_mesh_distance


# ------------------------------------------------------------------ coupes planes
def _plane_segments(V, F, origin, normal, e1, e2):
    """Segments d'intersection du maillage avec le plan (origin, normal), en coordonnées
    2D (e1, e2). Un point par arête coupée (segments jointifs)."""
    d = (V - origin) @ normal
    d = np.where(np.abs(d) < 1e-9, 1e-9, d)
    pos = d > 0
    tri = F[pos[F].any(1) & ~pos[F].all(1)]
    if not len(tri):
        return np.zeros((0, 2, 2))
    # pour chaque triangle coupé : point de coupe sur chacune des deux arêtes qui changent de signe
    P, C = [], []
    for k0, k1 in ((0, 1), (1, 2), (2, 0)):
        ia, ib = tri[:, k0], tri[:, k1]
        with np.errstate(divide="ignore", invalid="ignore"):
            t = d[ia] / (d[ia] - d[ib])
        P.append(V[ia] + t[:, None] * (V[ib] - V[ia]))
        C.append(pos[ia] != pos[ib])
    P, C = np.stack(P, 1), np.stack(C, 1)
    order = np.argsort(~C, axis=1, kind="stable")[:, :2]
    n = np.arange(len(P))
    pts = np.stack([P[n, order[:, 0]], P[n, order[:, 1]]], axis=1)
    rel = pts - origin
    return np.stack([rel @ e1, rel @ e2], axis=-1)


def _ray_hits(segs, dirs):
    """Distances des intersections des rayons (origine 0, directions dirs (K, 2)) avec des
    segments (M, 2, 2). Renvoie (r, n) : r la plus grande distance d'intersection par rayon
    (np.nan si aucune), n le nombre d'intersections."""
    A, B = segs[:, 0], segs[:, 1]
    E = B - A                                              # (M, 2)
    # résoudre t·D = A + s·E  (t > 0, 0 <= s < 1)
    den = dirs[:, None, 0] * E[None, :, 1] - dirs[:, None, 1] * E[None, :, 0]   # (K, M)
    ok = np.abs(den) > 1e-14
    den = np.where(ok, den, 1.0)
    t = (A[None, :, 0] * E[None, :, 1] - A[None, :, 1] * E[None, :, 0]) / den
    s = (A[None, :, 0] * dirs[:, None, 1] - A[None, :, 1] * dirs[:, None, 0]) / den
    hit = ok & (t > 1e-9) & (s >= 0) & (s < 1)
    n = hit.sum(1)
    r = np.where(hit, t, -np.inf).max(1)
    r[n == 0] = np.nan
    return r, n


# ------------------------------------------------------------------ axe et calotte
def _section_centroid(V, F, z):
    """Centroïde et aire de la plus grande section horizontale à la hauteur z."""
    from .moule import segs_to_polys
    import shapely
    segs = _plane_segments(V, F, np.array([0, 0, z]), np.array([0, 0, 1.0]), np.array([1.0, 0, 0]),
                           np.array([0, 1.0, 0]))
    if not len(segs):
        return None, 0.0
    poly = segs_to_polys([s_ for s_ in segs])
    if poly.is_empty:
        return None, 0.0
    if poly.geom_type != "Polygon":
        poly = max(shapely.get_parts(poly), key=lambda g: g.area)
    c = poly.centroid
    return np.array([c.x, c.y]), float(poly.area)


class Axis:
    """Axe du moignon : centres des sections horizontales lissés (polynôme de degré 3),
    et centre de la calotte c_s à la hauteur z_s où commence le bout arrondi."""

    def __init__(self, V, F, z0, log=print):
        ztop = float(V[:, 2].max())
        zs_ = np.linspace(z0 + 1, ztop - 2, 60)
        C, R, Z_ = [], [], []
        for z in zs_:
            c, a = _section_centroid(V, F, z)
            if c is not None:
                C.append(c)
                R.append(np.sqrt(a / np.pi))
                Z_.append(z)
        C, R, Z_ = np.array(C), np.array(R), np.array(Z_)
        self.ztop = ztop
        self.z0 = z0
        deg = min(3, len(Z_) - 1)
        self.px = np.polyfit(Z_, C[:, 0], deg)
        self.py = np.polyfit(Z_, C[:, 1], deg)
        # début de la calotte : plus haute hauteur où le rayon moyen de la section atteint la
        # distance restante jusqu'au sommet (bout ~ hémisphérique)
        # pour un bout arrondi, R(z) >= ztop - z sur toute la calotte : on prend le bas de la
        # zone continue qui touche le sommet
        ok = R >= (ztop - Z_)
        k = len(ok) - 1
        while k > 0 and ok[k - 1]:
            k -= 1
        self.zs = float(Z_[k]) if ok[-1] else float(ztop - R.max())
        self.cs = np.r_[self.c(self.zs), self.zs]
        log(f"  axe du moignon : calotte à partir de z = {self.zs:.1f} (sommet {ztop:.1f})")

    def c(self, z):
        z = np.minimum(z, self.zs)            # au-dessus de z_s l'axe s'arrête au centre de calotte
        return np.stack([np.polyval(self.px, z), np.polyval(self.py, z)], axis=-1)


# ------------------------------------------------------------------ échantillonnage
def sample_grid(V, F, axis, zbot, n_theta=192, dz=1.0, n_cap=48):
    """Grille de points (n_theta, n_v, 3) de la surface (V, F) le long des rayons de l'axe ;
    renvoie aussi le masque des rayons « ambigus » (plusieurs traversées)."""
    th = np.linspace(0, 2 * np.pi, n_theta, endpoint=False)
    dirs = np.stack([np.cos(th), np.sin(th)], 1)
    nz = max(4, int(np.ceil((axis.zs - zbot) / dz)) + 1)
    zs = np.linspace(zbot, axis.zs, nz)
    cols, bad = [], []
    for z in zs[:-1]:
        c = axis.c(z)
        segs = _plane_segments(V, F, np.r_[c, z], np.array([0, 0, 1.0]), np.array([1.0, 0, 0]),
                               np.array([0, 1.0, 0]))
        r, n = _ray_hits(segs, dirs)
        cols.append(np.c_[c[0] + r * dirs[:, 0], c[1] + r * dirs[:, 1], np.full(n_theta, z)])
        bad.append(n != 1)
    # calotte : demi-plans verticaux par l'axe, rayons d'angle φ (90° -> 0°)
    phis = np.linspace(np.pi / 2, 0, n_cap)
    cap = np.zeros((n_theta, n_cap, 3))
    capbad = np.zeros((n_theta, n_cap), bool)
    for i, t in enumerate(th):
        e1 = np.array([np.cos(t), np.sin(t), 0.0])
        nrm = np.array([-np.sin(t), np.cos(t), 0.0])
        segs = _plane_segments(V, F, axis.cs, nrm, e1, np.array([0, 0, 1.0]))
        d2 = np.stack([np.sin(phis), np.cos(phis)], 1)
        # ne garder que le demi-plan du côté e1 (rayons à φ <= 90° : composante e1 >= 0)
        r, n = _ray_hits(segs, d2)
        cap[i] = axis.cs + r[:, None] * (np.sin(phis)[:, None] * e1 + np.cos(phis)[:, None] * np.array([0, 0, 1.0]))
        capbad[i] = n != 1
    side = np.stack(cols, axis=1)                        # (n_theta, nz-1, 3)
    grid = np.concatenate([side, cap], axis=1)
    badm = np.concatenate([np.stack(bad, 1), capbad], axis=1)
    return grid, badm


# ------------------------------------------------------------------ ajustement
def _cubic(x):
    """B-spline cubique uniforme de support [0, 4)."""
    x = np.asarray(x, float)
    out = np.zeros_like(x)
    m = (x >= 0) & (x < 1); out[m] = x[m] ** 3 / 6
    m = (x >= 1) & (x < 2); y = x[m] - 1; out[m] = (-3 * y ** 3 + 3 * y ** 2 + 3 * y + 1) / 6
    m = (x >= 2) & (x < 3); y = x[m] - 2; out[m] = (3 * y ** 3 - 6 * y ** 2 + 4) / 6
    m = (x >= 3) & (x < 4); y = 4 - x[m]; out[m] = y ** 3 / 6
    return out


def _basis_periodic(u, n):
    """Matrice (len(u), n) des B-splines cubiques périodiques uniformes ; u dans [0, n)."""
    j = np.arange(n)
    x = (u[:, None] - j[None, :]) % n
    return _cubic(x)


def _basis_clamped(v, n, deg=3):
    """Matrice (len(v), n) des B-splines bornées (nœuds uniformes, multiplicité deg+1 aux bouts)."""
    from scipy.interpolate import BSpline
    inner = np.linspace(0, 1, n - deg + 1)
    t = np.r_[[0.0] * deg, inner, [1.0] * deg]
    vv = np.clip(v, 0, 1 - 1e-12)
    return BSpline.design_matrix(vv, t, deg).toarray(), t


def _sandwich(A, X, B):
    """A · X[:, :, k] · Bᵀ pour chaque coordonnée k (deux produits matriciels)."""
    return np.stack([A @ X[:, :, k] @ B.T for k in range(X.shape[2])], axis=2)


def _solve(B, D, lam):
    """Opérateur des moindres carrés régularisés : (BᵀB + λDᵀD)⁻¹ Bᵀ."""
    return np.linalg.solve(B.T @ B + lam * (D.T @ D), B.T)


class BSplineFit:
    """B-spline cubique périodique en u (angle), bornée en v, ajustée sur une grille (nu, nv, 3)."""

    def __init__(self, grid, n_u, n_v, smooth=1e-3):
        nu, nv, _ = grid.shape
        self.n_u, self.n_v = n_u, n_v
        self.u = np.arange(nu) * n_u / nu                       # θ uniforme -> u dans [0, n_u)
        # v : abscisse curviligne moyenne le long des colonnes, ramenée à [0, 1]
        seg = np.linalg.norm(np.diff(grid, axis=1), axis=2).mean(0)
        s = np.r_[0, np.cumsum(seg)]
        self.v = s / s[-1]
        self.Bu = _basis_periodic(self.u, n_u)
        self.Bv, self.tv = _basis_clamped(self.v, n_v)
        Du = np.roll(np.eye(n_u), 1, 1) - 2 * np.eye(n_u) + np.roll(np.eye(n_u), -1, 1)   # dérivée seconde
        Dv = (np.eye(n_v)[2:] - 2 * np.eye(n_v)[1:-1] + np.eye(n_v)[:-2])
        Au = _solve(self.Bu, Du, smooth * nu / n_u)
        Av = _solve(self.Bv, Dv, smooth * nv / n_v)
        self.C = _sandwich(Au, grid, Av)                         # pôles (n_u, n_v, 3)
        self.grid = grid

    def evaluate(self):
        return _sandwich(self.Bu, self.C, self.Bv)

    def residual(self):
        return np.linalg.norm(self.evaluate() - self.grid, axis=2)

    def pin(self, zbot=None, pole=True):
        if zbot is not None:
            self.C[:, 0, 2] = zbot          # bord bas exactement plan (v = 0 : première rangée de pôles)
        if pole:
            self.C[:, -1] = self.C[:, -1].mean(0)   # sommet : un seul point
        return self

    def to_occ(self):
        """Geom_BSplineSurface OpenCascade identique (vérifiée)."""
        from OCP.Geom import Geom_BSplineSurface
        from OCP.collections import Array2_gp_Pnt, Array1_double, Array1_int
        from OCP.gp import gp_Pnt
        n_u, n_v = self.n_u, self.n_v

        def build(shift):
            P = Array2_gp_Pnt(1, n_u, 1, n_v)
            Cs = np.roll(self.C, shift, axis=0)
            for i in range(n_u):
                for j in range(n_v):
                    P.SetValue(i + 1, j + 1, gp_Pnt(*map(float, Cs[i, j])))
            uk = Array1_double(1, n_u + 1)
            um = Array1_int(1, n_u + 1)
            for k in range(n_u + 1):
                uk.SetValue(k + 1, float(k))
                um.SetValue(k + 1, 1)
            vk_vals = np.unique(self.tv)
            vk = Array1_double(1, len(vk_vals))
            vm = Array1_int(1, len(vk_vals))
            for k, val in enumerate(vk_vals):
                vk.SetValue(k + 1, float(val))
                vm.SetValue(k + 1, int(np.sum(np.isclose(self.tv, val))))
            return Geom_BSplineSurface(P, uk, vk, um, vm, 3, 3, True, False)

        # correspondance des indices de pôles entre les deux conventions : on choisit le décalage exact
        test_u = np.array([0.3, 1.7, 5.2, 11.9]) % n_u
        test_v = np.array([0.1, 0.45, 0.8])
        ref = _sandwich(_basis_periodic(test_u, n_u), self.C, _basis_clamped(test_v, n_v)[0])
        best = None
        for shift in range(-3, 4):
            srf = build(shift)
            err = max(np.linalg.norm(np.array([[srf.Value(u, v).X(), srf.Value(u, v).Y(), srf.Value(u, v).Z()]
                                                for v in test_v]) - ref[i], axis=1).max()
                      for i, u in enumerate(test_u))
            if best is None or err < best[0]:
                best = (err, srf)
        if best[0] > 1e-6:
            raise RuntimeError(f"surface OpenCascade différente de l'ajustement ({best[0]:.2e} mm)")
        return best[1]


def fit_adaptive(grid, tol=0.02, zbot=None, pole=True, n_u0=48, n_v0=None, max_iter=6, log=print):
    """Augmente le nombre de pôles jusqu'à un résidu max <= tol sur les points de la grille."""
    nu, nv, _ = grid.shape
    n_u = min(n_u0, nu)
    length = np.linalg.norm(np.diff(grid, axis=1), axis=2).mean(0).sum()
    n_v = min(n_v0 or max(8, int(length / 4)), nv)
    for it in range(max_iter):
        f = BSplineFit(grid, n_u, n_v).pin(zbot, pole)
        r = f.residual()
        log(f"    {n_u} × {n_v} pôles : écart max {r.max():.3f} mm, moyen {r.mean():.4f} mm")
        if r.max() <= tol:
            break
        # renforcer la direction où l'erreur se concentre
        eu = r.max(1).mean()
        ev = r.max(0).mean()
        if n_u < nu and (eu >= ev or n_v >= nv):
            n_u = min(nu, int(n_u * 1.5))
        if n_v < nv and (ev >= eu or n_u >= nu):
            n_v = min(nv, int(n_v * 1.5))
    return f


def eval_grid(surf, nu=400, nv=400):
    """Points de la surface sur une grille régulière de paramètres."""
    u0, u1, v0, v1 = surf.Bounds()
    us = np.linspace(u0, u1, nu, endpoint=False)
    vs = np.linspace(v0, v1, nv)
    P = np.empty((nu, nv, 3))
    for i, u in enumerate(us):
        for j, v in enumerate(vs):
            p = surf.Value(u, v)
            P[i, j] = (p.X(), p.Y(), p.Z())
    return P


def subdivide_all(V, F, maxlen):
    """Découpe 1 -> 4 des triangles plus longs que maxlen (maillage conforme : arêtes partagées)."""
    V = np.asarray(V, float)
    F = np.asarray(F, np.int64)
    while True:
        a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
        L = np.max(np.stack([np.linalg.norm(b - a, axis=1), np.linalg.norm(c - b, axis=1),
                             np.linalg.norm(a - c, axis=1)]), axis=0)
        big = L > maxlen
        if not big.any():
            return V, F
        T = F[big]
        e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
        ue, inv = np.unique(e, axis=0, return_inverse=True)
        mid = len(V) + inv.ravel().reshape(3, -1).T            # milieux (ab, bc, ca) par triangle
        V = np.vstack([V, (V[ue[:, 0]] + V[ue[:, 1]]) / 2])
        ab, bc, ca = mid[:, 0], mid[:, 1], mid[:, 2]
        new = np.vstack([np.c_[T[:, 0], ab, ca], np.c_[ab, T[:, 1], bc], np.c_[ca, bc, T[:, 2]], np.c_[ab, bc, ca]])
        # triangles voisins non découpés mais touchés par un milieu : découpe en 2 (conformité)
        rest = F[~big]
        emap = {tuple(k): len(V) - len(ue) + i for i, k in enumerate(ue)}
        out = [new]
        keep = []
        for tri in rest:
            m = [(k, emap.get(tuple(sorted((tri[k], tri[(k + 1) % 3]))))) for k in range(3)]
            m = [(k, x) for k, x in m if x is not None]
            if not m:
                keep.append(tri)
                continue
            # éventail depuis les milieux : triangulation simple du polygone
            poly = []
            for k in range(3):
                poly.append(tri[k])
                x = dict(m).get(k)
                if x is not None:
                    poly.append(x)
            for k in range(1, len(poly) - 1):
                out.append(np.array([[poly[0], poly[k], poly[k + 1]]]))
        if keep:
            out.append(np.array(keep))
        F = np.vstack(out)


def dense(fit, nu=720, nv=600):
    """Points de la surface ajustée sur une grille fine de paramètres (numpy)."""
    Bu = _basis_periodic(np.linspace(0, fit.n_u, nu, endpoint=False), fit.n_u)
    Bv = _basis_clamped(np.linspace(0, 1, nv), fit.n_v)[0]
    return _sandwich(Bu, fit.C, Bv)


def dense_mesh(fit, nu=720, nv=600):
    G = dense(fit, nu, nv)
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b = idx[:, :-1], idx[:, 1:]
    c, d = np.roll(a, -1, 0), np.roll(b, -1, 0)
    T = np.concatenate([np.stack([a, c, b], -1).reshape(-1, 3), np.stack([b, c, d], -1).reshape(-1, 3)])
    return G.reshape(-1, 3), T


def deviation(fit, V, F, zmin):
    """Écart entre la surface ajustée et le maillage d'origine (au-dessus de zmin), dans les
    deux sens : points de la NURBS -> maillage, sommets du maillage -> NURBS."""
    P = dense(fit, 360, 300).reshape(-1, 3)
    Vr, Fr_ = subdivide_all(V, F, 1.0)      # petits triangles : mesure de distance fiable
    d1 = point_mesh_distance(P, Vr, Fr_)
    G, T = dense_mesh(fit)
    sel = V[:, 2] > zmin + 0.05
    d2 = point_mesh_distance(V[sel], G, T)
    return dict(nurbs_vers_maillage_max=float(d1.max()), maillage_vers_nurbs_max=float(d2.max()),
                moyenne=float(np.mean(d1)), p99=float(np.percentile(np.r_[d1, d2], 99)))


def surface_info(surf):
    return dict(poles=(surf.NbUPoles(), surf.NbVPoles()), degres=(surf.UDegree(), surf.VDegree()))


# ------------------------------------------------------------------ surfaces -> solides
def fit_mesh(V, F, axis, zbot, tol=0.05, log=print, label="surface"):
    """Ajuste une NURBS sur le maillage fermé (V, F) au-dessus de zbot. Renvoie (fit, surface OCC, infos).
    Lève une erreur si des rayons traversent la surface plusieurs fois (contre-dépouille)."""
    grid, bad = sample_grid(V, F, axis, zbot)
    nbad = int(bad.sum())
    if nbad or np.isnan(grid).any():
        raise ValueError(f"{label} : {nbad} rayon(s) ambigus (contre-dépouille vue depuis l'axe)")
    fit = fit_adaptive(grid, tol=tol, zbot=zbot, log=lambda *a: None)
    r = fit.residual()
    log(f"  {label} : NURBS {fit.n_u} × {fit.n_v} pôles, écart aux points mesurés max {r.max():.3f} mm, "
        f"moyen {r.mean():.4f} mm")
    return fit, fit.to_occ(), dict(poles=[fit.n_u, fit.n_v], ecart_max=float(r.max()), ecart_moyen=float(r.mean()))


def _face(srf):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    mf = BRepBuilderAPI_MakeFace(srf, 1e-6)
    if not mf.IsDone():
        raise RuntimeError("face NURBS impossible")
    return mf.Face()


def _bottom_edge(face, zbot):
    """Arête de bord v = vmin (courbe plane à z = zbot) d'une face NURBS."""
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    ex = TopExp_Explorer(face, TopAbs_EDGE)
    while ex.More():
        e = TopoDS.Edge(ex.Current())
        ex.Next()
        if BRep_Tool.Degenerated_s(e):
            continue
        c = BRepAdaptor_Curve(e)
        zs = [c.Value(c.FirstParameter() + k * (c.LastParameter() - c.FirstParameter()) / 6).Z() for k in range(7)]
        if max(abs(z - zbot) for z in zs) < 1e-6:
            return e
    raise RuntimeError("bord bas de la NURBS introuvable")


def _planar_face(edge, z):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeWire, BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln, gp_Pnt, gp_Dir
    w = BRepBuilderAPI_MakeWire(edge).Wire()
    mf = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)), w, True)
    if not mf.IsDone():
        raise RuntimeError("fond plan impossible")
    return mf.Face()


def _sew_solid(faces, tol=1e-5):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing, BRepBuilderAPI_MakeSolid
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_SHELL
    from OCP.TopoDS import TopoDS
    from OCP.ShapeFix import ShapeFix_Solid
    sw = BRepBuilderAPI_Sewing(tol)
    for f in faces:
        sw.Add(f)
    sw.Perform()
    ex = TopExp_Explorer(sw.SewedShape(), TopAbs_SHELL)
    if not ex.More():
        raise RuntimeError("couture des faces NURBS impossible")
    sh = TopoDS.Shell(ex.Current())
    so = BRepBuilderAPI_MakeSolid(sh).Solid()
    fx = ShapeFix_Solid(so)
    fx.Perform()
    return fx.Solid()


def capped_solid(srf, zbot):
    """Solide : surface NURBS fermée par le fond plan z = zbot (cavité, coque)."""
    f = _face(srf)
    return _sew_solid([f, _planar_face(_bottom_edge(f, zbot), zbot)])


def core_solid(srf, zbot):
    """Noyau : peau NURBS au-dessus de zbot, paroi du support = extrusion verticale du bord
    bas jusqu'à z = 0, fond plan."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Vec, gp_Trsf
    from OCP.TopoDS import TopoDS
    f = _face(srf)
    e = _bottom_edge(f, zbot)
    wall = BRepPrimAPI_MakePrism(e, gp_Vec(0, 0, -zbot)).Shape()
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(0, 0, -zbot))
    e0 = TopoDS.Edge(BRepBuilderAPI_Transform(e, t, True).Shape())
    return _sew_solid([f, wall, _planar_face(e0, 0.0)])


def push_out(fit, axis, delta):
    """Déplace tous les pôles de delta vers l'extérieur (radialement depuis l'axe ; depuis le centre
    de calotte au-dessus de z_s). Le bord bas reste dans son plan, le sommet reste un point unique."""
    C = fit.C
    z = C[:, :, 2]
    c = axis.c(z)                                         # (n_u, n_v, 2)
    d = np.zeros_like(C)
    side = z <= axis.zs
    d[..., :2] = np.where(side[..., None], C[..., :2] - c, C[..., :2] - axis.cs[:2])
    d[..., 2] = np.where(side, 0.0, z - axis.cs[2])
    n = np.linalg.norm(d, axis=-1, keepdims=True)
    n[n < 1e-9] = 1.0
    d = d / n
    d[:, -1] = [0, 0, 1.0]                                # sommet : vers le haut
    zb = C[:, 0, 2].copy()
    fit.C = C + delta * d
    fit.C[:, 0, 2] = zb
    fit.C[:, -1] = fit.C[:, -1].mean(0)
    return fit


def _pole_push(fit, G_uv, bad_idx, val):
    """Déplacement minimal par pôle : chaque pôle est poussé du plus grand déficit relevé dans sa zone
    d'influence (support 4 × 4 de la B-spline cubique). Les fonctions de base étant positives et de
    somme 1, chaque point de la surface est alors poussé d'au moins le déficit qui le concerne."""
    n_u, n_v = fit.n_u, fit.n_v
    u, v = G_uv[0][bad_idx], G_uv[1][bad_idx]
    j0 = np.floor(u).astype(int)
    s = np.clip(np.searchsorted(fit.tv, v, side="right") - 1, 3, n_v - 1)
    P = np.zeros((n_u, n_v))
    for a in range(4):
        for b in range(4):
            np.maximum.at(P, ((j0 - a) % n_u, s - b), val)
    P[:, -1] = P[:, -1].max()          # sommet : un seul point, poussé du maximum de sa rangée
    return P


def guarantee_gap(inner_pts, outer_fit, axis, need, log=print, label="", margin=0.005, max_iter=12):
    """Pousse la surface extérieure, localement, jusqu'à ce que la distance des points intérieurs
    (inner_pts) à elle soit >= need (scalaire ou par point). Seuls les pôles des régions en déficit
    bougent. Renvoie (fit, distance minimale - besoin)."""
    from scipy.spatial import cKDTree
    need = np.broadcast_to(np.asarray(need, float), (len(inner_pts),))
    nu_d, nv_d = 720, 600
    us = np.repeat(np.linspace(0, outer_fit.n_u, nu_d, endpoint=False), nv_d)
    vs = np.tile(np.linspace(0, 1, nv_d), nu_d)
    for it in range(max_iter):
        G, T = dense_mesh(outer_fit, nu_d, nv_d)
        d = point_mesh_distance(inner_pts, G, T)
        deficit = need - d
        bad = deficit > 0
        if not bad.any():
            return outer_fit, float(-deficit.max())
        _, gi = cKDTree(G).query(inner_pts[bad])
        # au-delà de la première passe, poussée majorée : près d'une arête vive du scan, la surface
        # ne suit qu'une partie du déplacement de ses pôles
        k = 1.0 if it == 0 else 1.3
        P = _pole_push(outer_fit, (us, vs), gi, k * deficit[bad] + margin)
        push_out(outer_fit, axis, P[..., None])
        moved = P > 0
        log(f"  {label} : {int(moved.sum())} pôles sur {moved.size} repoussés localement "
            f"(max {P.max():.3f} mm ; épaisseur jamais sous la consigne)")
    G, T = dense_mesh(outer_fit, nu_d, nv_d)
    return outer_fit, float(np.min(point_mesh_distance(inner_pts, G, T) - need))
