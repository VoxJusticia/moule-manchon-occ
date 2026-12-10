"""Fenêtres 3D (pyvista) : tracé des zones et contrôle de l'épaisseur."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from . import zones as Z

AIDE = ("Clic gauche : point de la zone   |   Entrée : fermer le tracé\n"
        "puis clic gauche : région à épaissir   |   Retour arrière : annuler\n"
        "Haut / Bas : épaisseur ±0,5 mm   |   q : enregistrer et quitter")


def _poly(V, F):
    import pyvista as pv
    return pv.PolyData(V, np.hstack([np.full((len(F), 1), 3), F]).ravel())


def pick_zones(V, F, base, thick, out_json, existing=None):
    import pyvista as pv
    G = Z.build_graph(V, F)
    mesh = _poly(V, F)
    zones = list(existing or [])
    st = {"pts": [], "thick": float(thick), "path": None, "barrier": None, "lab": None}
    pl = pv.Plotter(title="zones d'épaisseur")
    pl.add_mesh(mesh, name="peau", color="#d9c3a5", smooth_shading=True)
    pl.add_text(AIDE, font_size=9, position="upper_left", name="aide")

    def refresh():
        T, _ = Z.thickness_field(V, F, base, zones, G=G, log=lambda *a: None)
        mesh["epaisseur"] = T
        pl.add_mesh(mesh, name="peau", scalars="epaisseur", cmap="viridis", smooth_shading=True,
                    clim=[base, max(base + 0.5, T.max())], scalar_bar_args={"title": "Épaisseur (mm)"})
        if st["pts"]:
            pl.add_points(np.array(st["pts"]), name="pts", color="red", point_size=12, render_points_as_spheres=True)
        else:
            pl.remove_actor("pts")
        if st["path"] is not None:
            pl.add_lines(np.repeat(V[np.r_[st["path"], st["path"][0]]], 2, axis=0)[1:-1], color="red", width=4,
                         name="trace")
        else:
            pl.remove_actor("trace")
        etat = ("cliquer la région à épaisser" if st["path"] is not None else
                f"{len(st['pts'])} point(s) : cliquer la courbe fermée")
        pl.add_text(f"Zones : {len(zones)}   |   zone en cours : {st['thick']:.1f} mm, {etat}   |   base {base} mm",
                    font_size=10, position="lower_left", name="etat")

    def on_pick(point, *args):
        if point is None:
            return
        p = np.asarray(point, float)
        if st["path"] is None:
            st["pts"].append(p.tolist())
        else:  # choix de la région
            i = int(Z.nearest_vertices(V, [p])[0])
            if st["lab"][i] < 0:
                return
            zones.append({"points": st["pts"], "thick": st["thick"], "falloff": 0, "select": [p.tolist()]})
            st.update(pts=[], path=None, barrier=None, lab=None)
        refresh()

    def close_path():
        if len(st["pts"]) < 3 or st["path"] is not None:
            return
        idx = Z.nearest_vertices(V, st["pts"])
        path = Z.closed_path(G, idx)
        bar = np.zeros(len(V), bool)
        bar[path] = True
        lab, sizes, bar = Z.regions(G, bar)
        st.update(path=path, barrier=bar, lab=lab)
        refresh()

    def undo():
        if st["path"] is not None:
            st.update(path=None, barrier=None, lab=None)
        elif st["pts"]:
            st["pts"].pop()
        elif zones:
            zones.pop()
        refresh()

    def chg(d):
        st["thick"] = max(base, st["thick"] + d)
        refresh()

    pl.enable_surface_point_picking(callback=on_pick, left_clicking=True, show_point=False, show_message=False)
    pl.add_key_event("Return", close_path)
    pl.add_key_event("BackSpace", undo)
    pl.add_key_event("Up", lambda: chg(0.5))
    pl.add_key_event("Down", lambda: chg(-0.5))
    refresh()
    pl.show()
    Path(out_json).write_text(json.dumps({"base": base, "zones": zones}, indent=2), encoding="utf-8")
    return zones


def view(mesure_npz, resultat):
    """Peau colorée par l'écart (épaisseur réelle - consigne) + surface extérieure translucide."""
    import pyvista as pv
    from .io_occ import read_stl, weld
    d = np.load(mesure_npz)
    skin = _poly(d["V"], d["F"])
    skin["epaisseur reelle (mm)"] = d["th"]
    skin["ecart (mm)"] = d["th"] - d["T"]
    Vo, Fo = weld(*read_stl(resultat))
    pl = pv.Plotter(shape=(1, 2), title="contrôle d'épaisseur")
    pl.subplot(0, 0)
    pl.add_text("Épaisseur réelle mesurée", font_size=10)
    pl.add_mesh(skin.copy(), scalars="epaisseur reelle (mm)", cmap="viridis", smooth_shading=True)
    pl.add_mesh(_poly(Vo, Fo), color="white", opacity=0.25)
    pl.subplot(0, 1)
    pl.add_text("Écart à la consigne (>= 0 attendu)", font_size=10)
    e = skin["ecart (mm)"]
    pl.add_mesh(skin, scalars="ecart (mm)", cmap="RdYlGn", clim=[-0.1, max(0.1, float(np.percentile(e, 99)))],
                smooth_shading=True)
    pl.link_views()
    pl.show()
