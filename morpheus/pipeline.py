"""Chaîne complète : lecture -> champ d'épaisseur -> décalage réel -> mesure -> export."""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np

from . import io_occ, zones as Z
from .offset import offset_mesh, decimate, point_mesh_distance

from .chemins import dossier_cache

CACHE = dossier_cache()


def load_skin(path, log=print):
    """Lit la peau (STEP/STL) ; mise en cache .npz (la lecture STEP est lente)."""
    path = Path(path)
    st = path.stat()
    key = hashlib.sha1(f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:16]
    CACHE.mkdir(parents=True, exist_ok=True)
    cf = CACHE / f"{path.stem}_{key}.npz"
    if cf.exists():
        d = np.load(cf)
        log(f"Peau (cache) : {path.name}")
        return d["V"], d["F"]
    t = time.time()
    log(f"Lecture de {path.name} (OpenCascade)…")
    V, F = io_occ.read_mesh(path)
    np.savez(cf, V=V, F=F)
    log(f"  {len(F):,} triangles, {len(V):,} sommets ({time.time() - t:.1f} s)")
    return V, F


# rotations directes qui amènent l'axe vertical choisi sur +Z
_ORIENT = {
    "Z": np.eye(3),
    "Y": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float),    # (x, y, z) -> (x, -z, y)
    "X": np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], float),    # (x, y, z) -> (-z, y, x)
}


def orient_up(V, axe="Z"):
    """Repère de travail : l'axe vertical du moignon (choisi au chargement) devient Z."""
    return np.asarray(V, float) @ _ORIENT[str(axe).upper()].T


def check_skin(V, F):
    nb, nm = io_occ.edge_check(F)
    if nb or nm:
        raise ValueError(f"La peau doit être un maillage fermé : {nb} arêtes de bord, "
                         f"{nm} arêtes non-manifold. Réparer le fichier d'entrée.")


def run(entree, sortie, base, zones=None, pas=0.5, mode="volume", formats=("stl", "step"),
        step_triangles=60000, log=print):
    """
    entree : STEP/STL de la peau (fermée) ; sortie : préfixe des fichiers produits.
    base : épaisseur de base (mm) ; zones : liste de zones (voir zones.thickness_field).
    mode : "volume" (peau + épaisseur, solide plein) ou "coque" (épaisseur seule, creuse).
    """
    t0 = time.time()
    sortie = Path(sortie)
    sortie.parent.mkdir(parents=True, exist_ok=True)
    V, F = load_skin(entree, log)
    check_skin(V, F)

    log("Champ d'épaisseur…")
    T, infos = Z.thickness_field(V, F, base, zones or [], log=log)

    log("Décalage réel (level-set, épaisseur variable)…")
    Vo, Fo = offset_mesh(V, F, T, h=pas, log=log)

    log("Mesure de l'épaisseur obtenue…")
    th = point_mesh_distance(V, Vo, Fo)
    rep = report(V, F, T, th, infos, Vo, Fo, base, pas, mode, entree)

    files = []
    if "stl" in formats:
        p = sortie.with_suffix(".stl")
        if mode == "coque":
            io_occ.write_stl(p, np.vstack([Vo, V]), np.vstack([Fo, F[:, ::-1] + len(Vo)]))
        else:
            io_occ.write_stl(p, Vo, Fo)
        files.append(str(p))
    if "step" in formats:
        log(f"Export STEP (décimation à {step_triangles:,} triangles)…")
        Vd, Fd = decimate(Vo, Fo, step_triangles, log=log) if step_triangles else (Vo, Fo)
        thd = point_mesh_distance(V, Vd, Fd)
        rep["step"] = {"triangles": int(len(Fd)), "ecart_min_mm": float((thd - T).min()),
                       "pct_sommets_ok": float(100 * (thd >= T).mean())}
        p = sortie.with_suffix(".step")
        if mode == "coque":
            info = io_occ.write_step(p, [Vd, V], [Fd, F[:, ::-1]])
        else:
            info = io_occ.write_step(p, Vd, Fd)
        rep["step"].update(info)
        files.append(str(p))
        if rep["step"]["ecart_min_mm"] < 0:
            log(f"  ATTENTION : après décimation, épaisseur min {rep['step']['ecart_min_mm']:+.3f} mm "
                f"sous la consigne. Augmenter --step-triangles.")
    np.savez(sortie.with_name(sortie.name + "_mesure.npz"), V=V, F=F, T=T, th=th)
    rep["fichiers"] = files
    rep["duree_s"] = round(time.time() - t0, 1)
    p = sortie.with_name(sortie.name + "_rapport.json")
    p.write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    files.append(str(p))
    print_report(rep, log)
    return rep


def report(V, F, T, th, infos, Vo, Fo, base, pas, mode, entree):
    d = th - T
    vol_in = io_occ.signed_volume(V, F)
    vol_out = io_occ.signed_volume(Vo, Fo)
    nb, nm = io_occ.edge_check(Fo)
    rep = {
        "entree": str(entree), "mode": mode, "base_mm": base, "pas_grille_mm": pas,
        "surface_exterieure": {"triangles": int(len(Fo)), "aretes_bord": nb, "aretes_non_manifold": nm,
                               "fermee": nb == 0 and nm == 0},
        "volume_epaisseur_cm3": round((vol_out - vol_in) / 1000, 2),
        "epaisseur": {
            "ecart_min_mm": float(d.min()), "ecart_median_mm": float(np.median(d)),
            "pct_sommets_ok": float(100 * (d >= 0).mean()),
        },
        "zones": [],
    }
    for k, z in enumerate(infos):
        m = z["in_zone"]
        tgt = z["thick"]
        tr = (~m) & (z["dist"] < z["falloff"])
        rep["zones"].append({
            "zone": k + 1, "cible_mm": tgt, "transition_mm": z["falloff"], "sommets": int(m.sum()),
            "min_mm": float(th[m].min()),
            "pct_sup_cible_moins_0_2": float(100 * (th[m] >= tgt - 0.2).mean()),
            "transition_ecart_min_mm": float(d[tr].min()) if tr.any() else None,
        })
    return rep


def print_report(rep, log=print):
    e = rep["epaisseur"]
    s = rep["surface_exterieure"]
    log("")
    log("=== Rapport ===")
    log(f"Surface extérieure : {s['triangles']:,} triangles, fermée : {'oui' if s['fermee'] else 'NON'}")
    log(f"Volume d'épaisseur : {rep['volume_epaisseur_cm3']} cm³")
    log(f"Épaisseur réelle - consigne : min {e['ecart_min_mm']:+.3f} mm, médiane {e['ecart_median_mm']:+.3f} mm, "
        f"{e['pct_sommets_ok']:.2f} % des sommets >= consigne")
    for z in rep["zones"]:
        log(f"Zone {z['zone']} ({z['cible_mm']} mm) : min {z['min_mm']:.3f} mm, "
            f"{z['pct_sup_cible_moins_0_2']:.1f} % >= {z['cible_mm'] - 0.2:.1f} mm, "
            f"transition : écart min {z['transition_ecart_min_mm']:+.3f} mm")
    if "step" in rep:
        st = rep["step"]
        log(f"STEP : {st['triangles']:,} faces, valide OpenCascade : {st.get('valide_occ')}, "
            f"écart min {st['ecart_min_mm']:+.3f} mm")
    for f in rep.get("fichiers", []):
        log(f"  -> {f}")
    log(f"Durée : {rep['duree_s']} s")
