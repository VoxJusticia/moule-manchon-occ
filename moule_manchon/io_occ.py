"""Entrées / sorties : STEP et STL via OpenCascade (OCP), maillages en numpy.

Un maillage est un couple (V, F) : V float64 (n, 3) en mm, F int64 (m, 3).
"""
from __future__ import annotations

import struct
from pathlib import Path

import numpy as np


# ---------------------------------------------------------------- maillage
def weld(V: np.ndarray, F: np.ndarray, tol: float = 1e-4):
    """Soude les sommets confondus (à tol près) et retire les triangles dégénérés."""
    key = np.round(V / tol).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    V2 = V[first]
    F2 = inv[F]
    ok = (F2[:, 0] != F2[:, 1]) & (F2[:, 1] != F2[:, 2]) & (F2[:, 0] != F2[:, 2])
    F2 = F2[ok]
    # doublons de triangles (même trio de sommets) : on garde le premier,
    # les paires opposées (a,b,c)/(a,c,b) sont toutes deux supprimées
    s = np.sort(F2, axis=1)
    _, idx, cnt = np.unique(s, axis=0, return_index=True, return_counts=True)
    keep = np.zeros(len(F2), bool)
    keep[idx[cnt == 1]] = True
    for i in idx[cnt > 1]:
        same = np.where((s == s[i]).all(1))[0]
        par = [_orient_sign(F2[j], s[i]) for j in same]
        if abs(sum(par)) == len(par):   # même orientation : doublon simple
            keep[same[0]] = True
    F2 = F2[keep]
    used = np.unique(F2)
    remap = -np.ones(len(V2), np.int64)
    remap[used] = np.arange(len(used))
    return V2[used], remap[F2]


def _orient_sign(f, s):
    k = list(f).index(s[0])
    return 1 if f[(k + 1) % 3] == s[1] else -1


def signed_volume(V, F):
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    return float(np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0)


def edge_check(F):
    """Nombre d'arêtes de bord (utilisées 1 fois) et non-manifold (>2 fois)."""
    e = np.sort(np.concatenate([F[:, [0, 1]], F[:, [1, 2]], F[:, [2, 0]]]), axis=1)
    _, cnt = np.unique(e, axis=0, return_counts=True)
    return int((cnt == 1).sum()), int((cnt > 2).sum())


# ---------------------------------------------------------------- lecture
def read_mesh(path: str | Path, lin_defl: float = 0.05, ang_defl: float = 0.3):
    path = Path(path)
    ext = path.suffix.lower()
    if ext in (".stl",):
        V, F = read_stl(path)
    elif ext in (".step", ".stp"):
        V, F = read_step(path, lin_defl, ang_defl)
    else:
        raise ValueError(f"Format non géré : {ext} (STEP ou STL)")
    V, F = weld(V, F)
    if signed_volume(V, F) < 0:
        F = F[:, ::-1].copy()
    return V, F


def read_stl(path):
    data = Path(path).read_bytes()
    n = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    if len(data) == 84 + 50 * n:
        rec = np.frombuffer(data, dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]),
                            count=n, offset=84)
        V = rec["v"].reshape(-1, 3).astype(np.float64)
    else:
        import re
        txt = data.decode("latin1")
        nums = re.findall(r"vertex\s+(\S+)\s+(\S+)\s+(\S+)", txt)
        V = np.array(nums, dtype=np.float64)
    F = np.arange(len(V)).reshape(-1, 3)
    return V, F


def read_step(path, lin_defl=0.05, ang_defl=0.3):
    """Lit un STEP avec OpenCascade et le triangule (BRepMesh)."""
    from OCP.STEPControl import STEPControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    r = STEPControl_Reader()
    if r.ReadFile(str(path)) != IFSelect_RetDone:
        raise IOError(f"Lecture STEP impossible : {path}")
    r.TransferRoots()
    shape = r.OneShape()
    BRepMesh_IncrementalMesh(shape, lin_defl, False, ang_defl, True)
    Vs, Fs, off = [], [], 0
    ex = TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        face = TopoDS.Face(ex.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is not None:
            trsf = loc.Transformation()
            nn = tri.NbNodes()
            pts = np.empty((nn, 3))
            for i in range(1, nn + 1):
                p = tri.Node(i).Transformed(trsf)
                pts[i - 1] = (p.X(), p.Y(), p.Z())
            nt = tri.NbTriangles()
            tr = np.empty((nt, 3), np.int64)
            for i in range(1, nt + 1):
                a, b, c = tri.Triangle(i).Get()
                tr[i - 1] = (a - 1, b - 1, c - 1)
            if face.Orientation() == TopAbs_REVERSED:
                tr = tr[:, ::-1]
            Vs.append(pts)
            Fs.append(tr + off)
            off += nn
        ex.Next()
    if not Vs:
        raise ValueError("Le STEP ne contient aucune face triangulable")
    return np.vstack(Vs), np.vstack(Fs)


# ---------------------------------------------------------------- écriture
def write_stl(path, V, F):
    V = np.asarray(V, np.float64)
    a, b, c = V[F[:, 0]], V[F[:, 1]], V[F[:, 2]]
    n = np.cross(b - a, c - a)
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-30
    rec = np.zeros(len(F), dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    rec["n"] = n
    rec["v"] = np.stack([a, b, c], axis=1)
    with open(path, "wb") as f:
        f.write(b"moule_manchon".ljust(80, b" "))
        f.write(struct.pack("<I", len(F)))
        f.write(rec.tobytes())


def mesh_to_solid(V, F):
    """Solide B-rep à facettes planes, arêtes partagées construites une seule fois
    (pas de couture, donc linéaire en nombre de triangles).
    V, F peuvent être des listes : une coque (shell) par maillage fermé ; la
    première est l'extérieur, les suivantes des cavités (orientées vers l'intérieur)."""
    if isinstance(V, (list, tuple)):
        shells = list(zip(V, F))
    else:
        shells = [(V, F)]
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Solid

    B = BRep_Builder()
    solid = TopoDS_Solid()
    B.MakeSolid(solid)
    for V, F in shells:
        B.Add(solid, _shell(B, np.asarray(V, float), F))
    return solid


def _shell(B, V, F):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
    from OCP.TopoDS import TopoDS_Shell, TopoDS_Wire, TopoDS
    from OCP.gp import gp_Pnt, gp_Pln, gp_Dir
    verts = [BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex() for p in V]
    edges = {}

    def edge(i, j):
        k = (i, j) if i < j else (j, i)
        e = edges.get(k)
        if e is None:
            e = BRepBuilderAPI_MakeEdge(verts[k[0]], verts[k[1]]).Edge()
            edges[k] = e
        return e if i < j else TopoDS.Edge(e.Reversed())

    shell = TopoDS_Shell()
    B.MakeShell(shell)
    for poly in F:          # triangles (m,3) ou polygones plans (listes d'indices)
        poly = [int(i) for i in poly]
        w = TopoDS_Wire()
        B.MakeWire(w)
        for k in range(len(poly)):
            B.Add(w, edge(poly[k], poly[(k + 1) % len(poly)]))
        P = V[poly]
        # normale de Newell (robuste pour un polygone plan quelconque)
        n = np.cross(P, np.roll(P, -1, axis=0)).sum(0)
        ln = np.linalg.norm(n)
        if ln < 1e-14:
            continue
        n /= ln
        pln = gp_Pln(gp_Pnt(*map(float, P.mean(0))), gp_Dir(*map(float, n)))
        f = BRepBuilderAPI_MakeFace(pln, w, True).Face()
        B.Add(shell, f)
    shell.Closed(True)
    return shell


def write_step(path, V, F, check=True):
    """V, F : un maillage fermé, ou des listes (extérieur puis cavités)."""
    from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
    from OCP.Interface import Interface_Static
    solid = mesh_to_solid(V, F)
    info = {}
    if check:
        from OCP.BRepCheck import BRepCheck_Analyzer
        from OCP.GProp import GProp_GProps
        from OCP.BRepGProp import BRepGProp
        g = GProp_GProps()
        BRepGProp.VolumeProperties_s(solid, g)
        info = {"valide_occ": bool(BRepCheck_Analyzer(solid).IsValid()), "volume_occ_mm3": g.Mass()}
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    w = STEPControl_Writer()
    w.Transfer(solid, STEPControl_AsIs)
    if w.Write(str(path)) != 1:
        raise IOError(f"Écriture STEP impossible : {path}")
    return info
