"""Épaississement réel de maillage (Python + OpenCascade).

  python -m morpheus                      interface (écran de démarrage, puis fenêtre)
  python -m morpheus scan.step            interface, scan ouvert
  python -m morpheus verifier             contrôle rapide de l'installation
  python -m morpheus zones  PEAU.step  -o zones.json  [--base 3] [--epaisseur 6]
  python -m morpheus epaissir PEAU.step -o sortie/moignon [--base 3] [--zones zones.json]
  python -m morpheus voir sortie/moignon
"""
from __future__ import annotations

import argparse
import json
import sys


COMMANDES = {"zones", "epaissir", "moule", "voir", "verifier", "-h", "--help"}


def verifier():
    """Contrôle rapide : bibliothèques, OpenCascade, décalage réel sur une sphère, GPU."""
    import time
    import numpy as np
    from . import __version__, accel
    t0 = time.time()
    print(f"Morpheus {__version__} — Python {sys.version.split()[0]}, {sys.platform}")
    import pyvista as pv
    import vtk  # noqa: F401
    import pyvistaqt  # noqa: F401
    from . import app, demarrage  # noqa: F401   interface complète (modules chargés, sans ouvrir de fenêtre)
    print("Interface : modules chargés")
    from . import occtools as O
    b = O.cut(O.box(0, 10, 0, 10, 0, 10), [O.box(2, 8, 2, 8, -1, 11)], checked=True)
    vol = O.volume(b)
    assert abs(vol - 640) < 1e-6, vol
    print(f"OpenCascade : booléen OK ({vol:.1f} mm³)")
    from .offset import offset_mesh
    s = pv.Sphere(radius=10, theta_resolution=40, phi_resolution=40).triangulate()
    V = np.asarray(s.points, float)
    F = s.faces.reshape(-1, 4)[:, 1:].astype(np.int64)
    Vo, Fo = offset_mesh(V, F, np.full(len(V), 2.0), h=0.5, log=lambda *a: None)[:2]
    r = np.linalg.norm(Vo, axis=1)
    assert 11.5 < r.mean() < 12.5, r.mean()
    print(f"Décalage réel : sphère 10 mm + 2 mm -> rayon moyen {r.mean():.2f} mm")
    print(f"Calcul : {accel.describe()}")
    print(f"OK en {time.time() - t0:.1f} s")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv or argv[0] not in COMMANDES:        # pas de commande : interface (fichiers éventuels)
        from .demarrage import lancer
        return lancer(argv)
    if sys.stdout is not None and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)   # progression visible tout de suite
    ap = argparse.ArgumentParser(prog="morpheus", description="Épaississement réel de maillage (OpenCascade)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    z = sub.add_parser("zones", help="tracer des zones d'épaisseur dans une fenêtre 3D")
    z.add_argument("entree")
    z.add_argument("-o", "--sortie", default="zones.json")
    z.add_argument("--base", type=float, default=3.0, help="épaisseur de base (mm), défaut 3")
    z.add_argument("--epaisseur", type=float, default=6.0, help="épaisseur des nouvelles zones (mm), défaut 6")
    z.add_argument("--reprendre", help="zones.json existant à compléter")

    e = sub.add_parser("epaissir", help="calculer l'épaississement et exporter")
    e.add_argument("entree", help="peau fermée : STEP ou STL")
    e.add_argument("-o", "--sortie", required=True, help="préfixe des fichiers de sortie")
    e.add_argument("--base", type=float, help="épaisseur de base (mm), défaut 3 ou celle du zones.json")
    e.add_argument("--zones", help="fichier zones.json")
    e.add_argument("--pas", type=float, default=0.5, help="pas de grille (mm), défaut 0,5")
    e.add_argument("--mode", choices=["volume", "coque"], default="volume",
                   help="volume = peau + épaisseur (cavité de moule) ; coque = épaisseur seule (silicone)")
    e.add_argument("--formats", default="stl,step")
    e.add_argument("--step-triangles", type=int, default=60000,
                   help="nombre de faces du STEP après décimation (0 = aucune), défaut 60000")

    m = sub.add_parser("moule", help="générer noyau + demi-moules A et B (STEP natifs)")
    m.add_argument("entree", help="peau fermée : STEP ou STL")
    m.add_argument("-o", "--sortie", required=True, help="dossier de sortie")
    m.add_argument("--config", help="fichier JSON {params, zones, tubes, axe, pas, faces_organiques} (interface)")
    m.add_argument("--axe", default="Z", choices=["X", "Y", "Z"], help="axe vertical du moignon dans le fichier")
    m.add_argument("--coupe", type=float, help="hauteur de coupe z (repère de travail, mm)")
    m.add_argument("--angle", type=float, help="angle de la normale au plan de joint (°), défaut auto")
    m.add_argument("--zones", help="zones.json (épaisseur silicone variable)")
    m.add_argument("--tube", action="append", default=[], metavar="X,Y,Z",
                   help="point d'injection (repère du scan), répétable")
    m.add_argument("--air", action="store_true", help="trous d'air")
    m.add_argument("--air-z", type=float, help="hauteur des trous d'air (repère moule), défaut milieu de la cavité")
    m.add_argument("--air-d", type=float, help="diamètre des trous d'air (mm), défaut 4")
    m.add_argument("--pas", type=float, default=0.5, help="pas de grille du décalage (mm)")
    m.add_argument("--surfaces", choices=["facettes", "nurbs", "nurbs-integral"], default="nurbs",
                   help="nurbs (défaut) = peau et cavité en vraies NURBS, extérieur de coque à facettes avec "
                        "congés ; facettes = tout à facettes ; nurbs-integral = tout en NURBS (expérimental, "
                        "congés coque / plaque souvent refusés)")
    m.add_argument("--faces-organiques", type=int, default=40000,
                   help="faces des surfaces cavité et coque après décimation, défaut 40000")
    m.add_argument("--param", action="append", default=[], metavar="NOM=VALEUR",
                   help="toute autre valeur de DEFAULTS (ex. boltPitch=25, shell=3)")

    sub.add_parser("verifier", help="contrôle rapide de l'installation (bibliothèques, OpenCascade, GPU)")

    v = sub.add_parser("voir", help="afficher le résultat et la carte d'épaisseur")
    v.add_argument("sortie", help="préfixe utilisé avec epaissir")

    a = ap.parse_args(argv)
    if a.cmd == "zones":
        from .pipeline import load_skin
        from .gui import pick_zones
        V, F = load_skin(a.entree)
        ex = json.load(open(a.reprendre, encoding="utf-8"))["zones"] if a.reprendre else None
        zs = pick_zones(V, F, a.base, a.epaisseur, a.sortie, ex)
        print(f"{len(zs)} zone(s) enregistrée(s) dans {a.sortie}")
    elif a.cmd == "epaissir":
        from .pipeline import run
        zones, base = [], 3.0
        if a.zones:
            cfg = json.load(open(a.zones, encoding="utf-8"))
            zones, base = cfg.get("zones", []), cfg.get("base", base)
        if a.base is not None:
            base = a.base
        run(a.entree, a.sortie, base, zones, pas=a.pas, mode=a.mode,
            formats=[f.strip() for f in a.formats.split(",") if f.strip()], step_triangles=a.step_triangles)
    elif a.cmd == "moule":
        from .moule import DEFAULTS
        from .moule_export import run_mold
        p = dict(zCut=a.coupe, partAngle=a.angle, airOn=1 if a.air else 0, airZ=a.air_z)
        if a.air_d is not None:
            p["airD"] = a.air_d
        zones = []
        if a.zones:
            cfg = json.load(open(a.zones, encoding="utf-8"))
            zones = cfg.get("zones", [])
            if "base" in cfg:
                p["liner"] = cfg["base"]
        for kv in a.param:
            k, v = kv.split("=", 1)
            if k not in DEFAULTS:
                ap.error(f"paramètre inconnu : {k}")
            try:
                v = float(v)
            except ValueError:
                pass
            p[k] = v
        tubes = [[float(c) for c in t.split(",")] for t in a.tube]
        axe, pas, nfo, surf = a.axe, a.pas, a.faces_organiques, a.surfaces
        if a.config:
            cfg = json.load(open(a.config, encoding="utf-8"))
            p.update({k: v for k, v in cfg.get("params", {}).items() if k in DEFAULTS})
            zones = cfg.get("zones", zones)
            tubes = cfg.get("tubes", tubes)
            axe = cfg.get("axe", axe)
            pas = cfg.get("pas", pas)
            nfo = cfg.get("faces_organiques", nfo)
            surf = cfg.get("surfaces", surf)
        if p.get("zCut") is None:
            ap.error("hauteur de coupe obligatoire (--coupe ou params.zCut dans --config)")
        run_mold(a.entree, a.sortie, p, zones=zones, tubes=tubes, pas=pas, faces_organiques=nfo, axe=axe,
                 surfaces=surf)
    elif a.cmd == "verifier":
        verifier()
    elif a.cmd == "voir":
        from pathlib import Path
        from .gui import view
        p = Path(a.sortie)
        view(p.with_name(p.name + "_mesure.npz"), p.with_suffix(".stl"))


if __name__ == "__main__":
    main()
