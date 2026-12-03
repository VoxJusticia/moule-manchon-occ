"""Petits outils OpenCascade : primitives, profils 2D, booléens, mesures, export."""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

from OCP.gp import gp_Pnt, gp_Dir, gp_Vec, gp_Ax2, gp_Pln, gp_Trsf, gp_Ax1
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_Transform, BRepBuilderAPI_MakeWire)
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse, BRepAlgoAPI_Cut, BRepAlgoAPI_Common
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet2d
from OCP.GeomAbs import GeomAbs_Arc
from OCP.TopExp import TopExp_Explorer
from OCP.TopAbs import TopAbs_FACE, TopAbs_VERTEX, TopAbs_SOLID, TopAbs_WIRE
from OCP.TopoDS import TopoDS
from OCP.BRep import BRep_Tool
from OCP.collections import List_TopoDS_Shape
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

BIG = 1e4


# ------------------------------------------------------------ primitives
def box(x0, x1, y0, y1, z0, z1):
    return BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape()


def cyl_x(x0, length, y, z, r):
    """Vrai cylindre d'axe X, de x0 à x0+length."""
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x0, y, z), gp_Dir(1, 0, 0)), r, length).Shape()


def cyl_z(x, y, z0, length, r):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z0), gp_Dir(0, 0, 1)), r, length).Shape()


def transform(shape, rot_z_deg=0.0, tx=(0, 0, 0)):
    t = gp_Trsf()
    t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), np.radians(rot_z_deg))
    t2 = gp_Trsf()
    t2.SetTranslation(gp_Vec(*map(float, tx)))
    return BRepBuilderAPI_Transform(shape, t2.Multiplied(t), True).Shape()


# ------------------------------------------------------------ profils 2D (plan XY, z = 0)
def poly_face(pts, plane="xy", c=0.0):
    """Face plane bornée par un polygone. plane : 'xy' (z=c), 'xz' (y=c)."""
    mp = BRepBuilderAPI_MakePolygon()
    for p in pts:
        if plane == "xy":
            mp.Add(gp_Pnt(float(p[0]), float(p[1]), c))
        else:
            mp.Add(gp_Pnt(float(p[0]), c, float(p[1])))
    mp.Close()
    return BRepBuilderAPI_MakeFace(mp.Wire(), True).Face()


def offset_face(face, d):
    """Décalage 2D d'un profil plan avec raccords en vrais arcs de cercle."""
    mo = BRepOffsetAPI_MakeOffset(face, GeomAbs_Arc)
    mo.Perform(d)
    if not mo.IsDone():
        raise RuntimeError("décalage 2D impossible")
    sh = mo.Shape()
    wires = []
    ex = TopExp_Explorer(sh, TopAbs_WIRE)
    while ex.More():
        wires.append(TopoDS.Wire(ex.Current()))
        ex.Next()
    if len(wires) != 1:
        raise RuntimeError(f"décalage 2D : {len(wires)} contours")
    return BRepBuilderAPI_MakeFace(wires[0], True).Face()


def fillet_face(face, pts_reflex, r):
    """Congés 2D (vrais arcs) aux sommets donnés (coordonnées xy)."""
    if r <= 0 or not len(pts_reflex):
        return face
    mf = BRepFilletAPI_MakeFillet2d(face)
    ex = TopExp_Explorer(face, TopAbs_VERTEX)
    seen = set()
    while ex.More():
        v = TopoDS.Vertex(ex.Current())
        p = BRep_Tool.Pnt_s(v)
        key = (round(p.X(), 6), round(p.Y(), 6))
        if key not in seen and any(abs(p.X() - q[0]) < 1e-6 and abs(p.Y() - q[1]) < 1e-6 for q in pts_reflex):
            seen.add(key)
            mf.AddFillet(v, r)
        ex.Next()
    mf.Build()
    if not mf.IsDone():
        raise RuntimeError("congés 2D impossibles")
    return TopoDS.Face(mf.Shape())


def extrude(face, z0, z1, axis="z"):
    """Extrusion d'une face (posée à 0 sur l'axe) entre z0 et z1."""
    v = {"z": (0, 0, 1), "y": (0, 1, 0), "x": (1, 0, 0)}[axis]
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(*[c * z0 for c in v]))
    f = BRepBuilderAPI_Transform(face, t, True).Shape()
    return BRepPrimAPI_MakePrism(f, gp_Vec(*[c * (z1 - z0) for c in v])).Shape()


# ------------------------------------------------------------ booléens
def _lst(shapes):
    L = List_TopoDS_Shape()
    for s in shapes:
        L.Append(s)
    return L


def _bop(cls, args, tools, fuzzy=1e-5):
    op = cls()
    op.SetArguments(_lst(args))
    op.SetTools(_lst(tools))
    op.SetRunParallel(True)
    if fuzzy:
        op.SetFuzzyValue(fuzzy)
    op.Build()
    if not op.IsDone():
        raise RuntimeError(f"{cls.__name__} : échec du booléen")
    return op.Shape()


FUZZY = (1e-5, 1e-4, 1e-6)


def _bop_checked(cls, args, tools, min_solids=1):
    """Booléen contrôlé : si le résultat est vide ou invalide, nouvel essai avec une autre
    tolérance floue (le résultat d'OpenCascade sur des faces à facettes en dépend parfois)."""
    last = None
    for fz in FUZZY:
        try:
            sh = _bop(cls, args, tools, fuzzy=fz)
        except RuntimeError as e:
            last = e
            continue
        if len(solids(sh)) >= min_solids and is_valid(sh):
            return sh
        last = RuntimeError(f"{cls.__name__} : résultat vide ou invalide (tolérance {fz})")
    raise last


def fuse(shapes, unify=False, checked=False):
    shapes = list(shapes)
    if len(shapes) == 1:
        return shapes[0]
    s = (_bop_checked if checked else _bop)(BRepAlgoAPI_Fuse, shapes[:1], shapes[1:])
    return unify_faces(s) if unify else s


def cut(a, tools, checked=False):
    tools = list(tools)
    if not tools:
        return a
    return (_bop_checked if checked else _bop)(BRepAlgoAPI_Cut, [a], tools)


def common(a, b, checked=False):
    return (_bop_checked if checked else _bop)(BRepAlgoAPI_Common, [a], [b])


def unify_faces(shape):
    """Fusionne les faces coplanaires/cocylindriques issues des booléens (faces paramétriques seulement)."""
    u = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
    u.Build()
    return u.Shape()


def half_space_x(sign):
    return box(0, BIG, -BIG, BIG, -BIG, BIG) if sign > 0 else box(-BIG, 0, -BIG, BIG, -BIG, BIG)


# ------------------------------------------------------------ mesures
def volume(shape):
    """Volume par intégration adaptative (précision relative 1e-6) : l'intégration rapide par défaut
    se trompe nettement sur les grandes faces B-spline (liner : -11 %)."""
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-6, False)
    return g.Mass()


def bbox(shape):
    b = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    lo, hi = b.CornerMin(), b.CornerMax()
    return np.array([[lo.X(), lo.Y(), lo.Z()], [hi.X(), hi.Y(), hi.Z()]])


def is_valid(shape):
    return bool(BRepCheck_Analyzer(shape).IsValid())


def count(shape, kind):
    n, ex = 0, TopExp_Explorer(shape, kind)
    while ex.More():
        n += 1
        ex.Next()
    return n


def solids(shape):
    out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def face_types(shape):
    from collections import Counter
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    c = Counter()
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        c[str(BRepAdaptor_Surface(TopoDS.Face(ex.Current())).GetType()).split("_")[-1]] += 1
        ex.Next()
    return dict(c)


def to_mesh(shape, defl=0.05):
    """Triangulation d'une forme (pour STL et mesures)."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopAbs import TopAbs_REVERSED
    BRepMesh_IncrementalMesh(shape, defl, False, 0.3, True)
    Vs, Fs, off = [], [], 0
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        face = TopoDS.Face(ex.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            tr = loc.Transformation()
            pts = np.array([[*(lambda p: (p.X(), p.Y(), p.Z()))(tri.Node(i).Transformed(tr))]
                            for i in range(1, tri.NbNodes() + 1)])
            t = np.array([tri.Triangle(i).Get() for i in range(1, tri.NbTriangles() + 1)], np.int64) - 1
            if face.Orientation() == TopAbs_REVERSED:
                t = t[:, ::-1]
            Vs.append(pts)
            Fs.append(t + off)
            off += len(pts)
        ex.Next()
    return np.vstack(Vs), np.vstack(Fs)


def write_step(path, shapes_named):
    """Écrit un ou plusieurs solides dans un STEP (mm)."""
    from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
    from OCP.Interface import Interface_Static
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    w = STEPControl_Writer()
    for s in shapes_named:
        w.Transfer(s, STEPControl_AsIs)
    if w.Write(str(path)) != 1:
        raise IOError(f"Écriture STEP impossible : {path}")


# ------------------------------------------------------------ congés 3D
def edge_mid(e):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    c = BRepAdaptor_Curve(e)
    p = c.Value(0.5 * (c.FirstParameter() + c.LastParameter()))
    return np.array([p.X(), p.Y(), p.Z()])


def classify_edges(shape, tang_deg=30.0):
    """Arêtes uniques classées 'concave' (angle rentrant) / 'convex' (saillant) ;
    les arêtes dont l'angle entre faces est < tang_deg sont tangentes (ignorées)."""
    from OCP.BRepOffset import BRepOffset_Analyse
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE
    a = BRepOffset_Analyse()
    a.Perform(shape, np.radians(tang_deg))
    out = {"concave": [], "convex": []}
    seen = set()
    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    while ex.More():
        e = TopoDS.Edge(ex.Current())
        ex.Next()
        if BRep_Tool.Degenerated_s(e):
            continue
        m = edge_mid(e)
        key = tuple(np.round(m, 6))
        if key in seen:
            continue
        seen.add(key)
        t = [str(i.Type()) for i in a.Type(e)]
        if not t:
            continue
        if all(x.endswith("Concave") for x in t):
            out["concave"].append((e, m))
        elif all(x.endswith("Convex") for x in t):
            out["convex"].append((e, m))
    return out


def fillet(shape, edges, r, log=print, label=""):
    """Congé de rayon r sur les arêtes données [(edge, milieu)]. Essai global, sinon
    arête par arête (les arêtes refusées sont comptées et laissées vives)."""
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.TopAbs import TopAbs_EDGE
    if not edges:
        return shape, 0, 0

    def build(sh, es):
        mf = BRepFilletAPI_MakeFillet(sh)
        for e in es:
            mf.Add(r, e)
        mf.Build()
        if not mf.IsDone():
            raise RuntimeError("congé")
        out = mf.Shape()
        if not is_valid(out):
            raise RuntimeError("congé invalide")
        return out

    try:
        return build(shape, [e for e, _ in edges]), len(edges), 0
    except Exception:
        pass
    mids = [m for _, m in edges]
    ok = bad = 0
    cur = shape

    def index(sh):
        es, ms = [], []
        ex = TopExp_Explorer(sh, TopAbs_EDGE)
        while ex.More():
            e = TopoDS.Edge(ex.Current())
            ex.Next()
            es.append(e)
            ms.append(edge_mid(e))
        return es, cKDTree(np.array(ms))

    es, kd = index(cur)
    for m in mids:
        d, i = kd.query(m)
        if d > 1e-6:          # absorbée par un congé voisin (chaîne tangente)
            continue
        try:
            cur = build(cur, [es[i]])
            ok += 1
            es, kd = index(cur)
        except Exception:
            bad += 1
    if bad:
        log(f"  {label} : {bad} arête(s) sans congé r={r} (géométrie trop petite)")
    return cur, ok, bad


def dist_to_shape(shape, pt):
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    v = BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, pt))).Vertex()
    d = BRepExtrema_DistShapeShape(shape, v)
    return d.Value() if d.IsDone() else np.inf


def spline_face(pts, min_step=0.05, nseg=4):
    """Face plane (z = 0) bornée par une B-spline fermée périodique passant exactement par
    les points du contour (sommets à moins de min_step fusionnés). Renvoie (face, écart max
    entre la courbe et le polygone d'origine)."""
    from OCP.GeomAPI import GeomAPI_Interpolate
    from OCP.collections import HArray1_gp_Pnt
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GeomAdaptor import GeomAdaptor_Curve
    from shapely.geometry import Polygon as _Poly
    P = [np.asarray(pts[0], float)]
    for q in np.asarray(pts, float)[1:]:
        if np.hypot(*(q - P[-1])) >= min_step:
            P.append(q)
    if np.hypot(*(P[-1] - P[0])) < min_step:
        P.pop()
    arr = HArray1_gp_Pnt(1, len(P))
    for i, q in enumerate(P):
        arr.SetValue(i + 1, gp_Pnt(float(q[0]), float(q[1]), 0.0))
    it = GeomAPI_Interpolate(arr, True, 1e-6)
    it.Perform()
    if not it.IsDone():
        raise RuntimeError("interpolation B-spline du contour impossible")
    crv = it.Curve()
    # la courbe fermée est coupée en `nseg` arêtes (raccords C2) : les congés OpenCascade
    # échouent le long d'une arête fermée sur elle-même
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    u0, u1 = crv.FirstParameter(), crv.LastParameter()
    us = np.linspace(u0, u1, nseg + 1)
    vs = [BRepBuilderAPI_MakeVertex(crv.Value(u)).Vertex() for u in us[:-1]]
    vs.append(vs[0])
    mw = BRepBuilderAPI_MakeWire()
    for k in range(nseg):
        mw.Add(BRepBuilderAPI_MakeEdge(crv, vs[k], vs[k + 1], us[k], us[k + 1]).Edge())
    face = BRepBuilderAPI_MakeFace(mw.Wire(), True).Face()
    # écart entre la courbe et le polygone
    ad = GeomAdaptor_Curve(crv)
    u0, u1 = ad.FirstParameter(), ad.LastParameter()
    us = np.linspace(u0, u1, 20 * len(P), endpoint=False)
    S = np.array([[ad.Value(u).X(), ad.Value(u).Y()] for u in us])
    ring = _Poly(np.asarray(pts, float)).exterior
    import shapely
    dev = float(np.max(shapely.distance(ring, shapely.points(S))))
    return face, dev


def compound(shapes):
    from OCP.TopoDS import TopoDS_Compound
    from OCP.BRep import BRep_Builder
    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def save_brep(shape, path):
    from OCP.BRepTools import BRepTools
    BRepTools.Write_s(shape, str(path))


def load_brep(path):
    from OCP.BRepTools import BRepTools
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Shape
    s = TopoDS_Shape()
    BRepTools.Read_s(s, str(path), BRep_Builder())
    return s
