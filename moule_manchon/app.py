"""Interface graphique (Qt + vue 3D pyvista).

    python -m moule_manchon.app

Panneau de paramètres à gauche (mêmes groupes que l'outil web), vue 3D à droite.
Le calcul du moule tourne dans un processus séparé (python -m moule_manchon moule
--config ...) : la fenêtre reste fluide et le calcul peut être annulé.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets
import pyvista as pv
from pyvistaqt import QtInteractor

from . import zones as Z
from .moule import DEFAULTS, MoldFrame, section_info
from .pipeline import load_skin, orient_up

ROOT = Path(__file__).resolve().parent.parent

# (clé, libellé, type) ; type : "f" nombre, "t" texte, "b" case, ("c", [choix]) liste
GROUPS = [
    ("Moule moignon (support)", [
        ("baseH", "Hauteur du support (mm)", "f"),
        ("ergAngles", "Ergots : angles (°)", "t"),
        ("ergW", "Largeur ergot (mm)", "f"),
        ("ergDepth", "Saillie ergot (mm)", "f"),
        ("ergH", "Hauteur ergot (mm)", "f"),
        ("ergZ", "Ergot : hauteur depuis le bas (mm)", "f"),
        ("ergClear", "Jeu ergot / poche (mm par face)", "f"),
        ("baseClear", "Jeu support / logement (mm par face)", "f"),
        ("drainOn", "Rainure de drain", "b"),
        ("drainAngle", "Drain : angle (°)", "f"),
        ("drainD", "Drain : Ø (mm)", "f"),
        ("drainDepth", "Drain : profondeur dans le support (mm)", "f"),
    ]),
    ("Moule", [
        ("shell", "Épaisseur de coque (mm)", "f"),
        ("partOffset", "Plan de joint : décalage (mm)", "f"),
    ]),
    ("Injection", [
        ("tubeID", "Tube : Ø intérieur (mm)", "f"),
        ("tubeOD", "Tube : Ø extérieur (mm)", "f"),
        ("tubeExt", "Tube : dépassement hors cadre (mm)", "f"),
        ("tubeSupport", "Renfort à 45° sous le tube", "b"),
        ("tubeFree", "Renfort : longueur libre au bout (mm)", "f"),
        ("tubeSupportW", "Renfort : largeur (mm, 0 = auto)", "f"),
    ]),
    ("Air sous pression", [
        ("airOn", "Trous d'air (un par demi-moule)", "b"),
        ("airD", "Trous d'air : Ø (mm)", "f"),
    ]),
    ("Vis d'assemblage", [
        ("boltD", "Ø des trous (mm)", "f"),
        ("boltMode", "Répartition", ("c", ["pas", "nombre"])),
        ("boltPitch", "Pas entre trous (mm)", "f"),
        ("boltN", "Nombre de trous", "f"),
        ("boltOffset", "Distance bord du trou / coque (mm)", "f"),
        ("pinOn", "Trous d'angle", "b"),
        ("pinD", "Trous d'angle : Ø (mm)", "f"),
        ("pinInset", "Trous d'angle : retrait en haut (mm)", "f"),
    ]),
    ("Cadre et plaque de joint", [
        ("plateT", "Plaque de joint (mm / demi-moule)", "f"),
        ("bottomT", "Fond (mm)", "f"),
        ("frameWall", "Paroi du cadre (mm)", "f"),
        ("frameLip", "Retour du cadre (mm)", "f"),
        ("frameGap", "Jeu coque / cadre (mm)", "f"),
        ("sideMargin", "Marge latérale (mm)", "f"),
        ("topMargin", "Marge en haut (mm)", "f"),
    ]),
    ("Congés", [
        ("filletIn", "Angles rentrants (mm)", "f"),
        ("filletOut", "Arêtes externes (mm)", "f"),
    ]),
]

# étapes du journal -> avancement (fraction)
MILESTONES = [
    ("Lecture de", 0.02), ("Section de coupe", 0.10), ("Noyau", 0.12), ("Cavité et coque", 0.15),
    ("champ calculé", 0.25), ("Logement du support", 0.30), ("Silhouette", 0.33), ("Cadre, plaque", 0.35),
    ("Coque + anneau", 0.40), ("arêtes externes arrondies", 0.50), ("distance prête", 0.60),
    ("raccordés", 0.66), ("Coque : cavité", 0.70), ("Cadre : cavité", 0.75), ("Assemblage", 0.78),
    ("Séparation", 0.86), ("Volume de silicone", 0.90), ("Export moule_moignon", 0.92),
    ("Export moule_final_A", 0.95), ("Export moule_final_B", 0.98), ("=== Moule ===", 1.0),
]

PIECES = [("moule_moignon", "Noyau", "#d9c3a5"), ("moule_final_A", "Demi-moule A", "#9fb8d6"),
          ("moule_final_B", "Demi-moule B", "#b9d6a8"), ("liner", "Liner (silicone)", "#e8a0b4")]


def _poly(V, F):
    return pv.PolyData(np.asarray(V, float), np.hstack([np.full((len(F), 1), 3), F]).ravel())


class LoadWorker(QtCore.QObject):
    done = QtCore.Signal(object, object)
    failed = QtCore.Signal(str)

    def __init__(self, path):
        super().__init__()
        self.path = path

    @QtCore.Slot()
    def run(self):
        try:
            V, F = load_skin(self.path, log=lambda *a: None)
            self.done.emit(V, F)
        except Exception as e:          # noqa: BLE001
            self.failed.emit(str(e))


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Moule de manchon (OpenCascade)")
        self.resize(1500, 950)
        self.path = None
        self.V0 = self.F = self.V = None
        self.G = None
        self.zones = []          # {points, thick, falloff, select}
        self.cur_pts = []        # tracé en cours
        self.cur_path = None
        self.cur_lab = None
        self.tube = None         # point d'injection (repère de travail)
        self.mode = None         # None | "zone" | "region" | "tube"
        self.info = None
        self.proc = None
        self.t_start = 0.0
        self.result_dir = None
        self._build_ui()
        self._preview_timer = QtCore.QTimer(self, singleShot=True, interval=250, timeout=self.update_preview)

    # ------------------------------------------------------------------ interface
    def _build_ui(self):
        split = QtWidgets.QSplitter()
        self.setCentralWidget(split)
        # --- panneau gauche
        left = QtWidgets.QWidget()
        lv = QtWidgets.QVBoxLayout(left)
        lv.setContentsMargins(6, 6, 6, 6)
        scroll = QtWidgets.QScrollArea(widgetResizable=True)
        inner = QtWidgets.QWidget()
        self.form = QtWidgets.QVBoxLayout(inner)
        scroll.setWidget(inner)
        lv.addWidget(scroll, 1)
        split.addWidget(left)
        # --- vue 3D
        right = QtWidgets.QWidget()
        rv = QtWidgets.QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        bar = QtWidgets.QHBoxLayout()
        self.layer_boxes = {}
        for key, lab in [("peau", "Peau"), ("coupe", "Plan de coupe"), ("joint", "Plan de joint"),
                         ("carte", "Carte des épaisseurs")] + [(k, l) for k, l, _ in PIECES]:
            cb = QtWidgets.QCheckBox(lab)
            cb.setChecked(key not in ("carte", "liner"))
            cb.toggled.connect(self.refresh_layers)
            bar.addWidget(cb)
            self.layer_boxes[key] = cb
        self.explode = QtWidgets.QCheckBox("Écarter")
        self.explode.toggled.connect(self.show_results)
        bar.addWidget(self.explode)
        bar.addStretch(1)
        rv.addLayout(bar)
        self.plotter = QtInteractor(right)
        self.plotter.set_background("#f4f5f7")
        self.plotter.add_axes()
        rv.addWidget(self.plotter.interactor, 1)
        self.status = QtWidgets.QLabel("Ouvrir un STEP ou un STL du moignon.")
        self.status.setStyleSheet("padding:4px")
        rv.addWidget(self.status)
        split.addWidget(right)
        split.setSizes([430, 1070])
        self.plotter.track_click_position(callback=self.on_right_click, side="right")

        # --- groupes de paramètres
        self.fields = {}
        g, f = self._group("Fichier")
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Ouvrir…")
        b.clicked.connect(self.open_file)
        row.addWidget(b)
        bp = QtWidgets.QPushButton("Projet…")
        bp.setToolTip("Ouvrir un projet enregistré (.json)")
        bp.clicked.connect(self.load_project)
        row.addWidget(bp)
        bs = QtWidgets.QPushButton("Enregistrer le projet")
        bs.clicked.connect(self.save_project)
        row.addWidget(bs)
        f.addRow(row)
        self.axis = QtWidgets.QComboBox()
        self.axis.addItems(["Z", "Y", "X"])
        self.axis.currentTextChanged.connect(self.reorient)
        f.addRow("Axe vertical du moignon", self.axis)
        self.file_info = QtWidgets.QLabel("—")
        self.file_info.setWordWrap(True)
        f.addRow(self.file_info)

        g, f = self._group("Coupe et plan de joint")
        self.zcut = QtWidgets.QDoubleSpinBox(decimals=1, singleStep=0.5, minimum=-1e4, maximum=1e4)
        self.zcut_slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.zcut_slider.setRange(0, 1000)
        self.zcut_slider.valueChanged.connect(self._slider_to_zcut)
        self.zcut.valueChanged.connect(self._zcut_changed)
        f.addRow("Hauteur de coupe (mm)", self.zcut)
        f.addRow(self.zcut_slider)
        self.part_auto = QtWidgets.QCheckBox("auto (inclinaison du moignon + 90°)")
        self.part_auto.setChecked(True)
        self.part_angle = QtWidgets.QDoubleSpinBox(decimals=3, minimum=-360, maximum=360, singleStep=1)
        self.part_angle.setEnabled(False)
        self.part_auto.toggled.connect(lambda on: (self.part_angle.setEnabled(not on), self.schedule_preview()))
        self.part_angle.valueChanged.connect(self.schedule_preview)
        f.addRow("Plan de joint : angle (°)", self.part_angle)
        f.addRow(self.part_auto)
        self.cut_info = QtWidgets.QLabel("")
        self.cut_info.setWordWrap(True)
        f.addRow(self.cut_info)

        g, f = self._group("Silicone")
        self.liner = self._num(DEFAULTS["liner"])
        self.liner.valueChanged.connect(self.refresh_skin)
        f.addRow("Épaisseur de base (mm)", self.liner)
        self.zone_thick = self._num(6.0)
        f.addRow("Épaisseur de la nouvelle zone (mm)", self.zone_thick)
        row = QtWidgets.QHBoxLayout()
        self.btn_zone = QtWidgets.QPushButton("+ Nouvelle zone")
        self.btn_zone.clicked.connect(self.start_zone)
        self.btn_close = QtWidgets.QPushButton("Fermer le tracé")
        self.btn_close.clicked.connect(self.close_zone)
        self.btn_close.setEnabled(False)
        self.btn_undo = QtWidgets.QPushButton("Annuler le point")
        self.btn_undo.clicked.connect(self.undo_point)
        for w in (self.btn_zone, self.btn_close, self.btn_undo):
            row.addWidget(w)
        f.addRow(row)
        self.zone_list = QtWidgets.QListWidget()
        self.zone_list.setMaximumHeight(90)
        f.addRow(self.zone_list)
        bz = QtWidgets.QPushButton("Supprimer la zone sélectionnée")
        bz.clicked.connect(self.delete_zone)
        f.addRow(bz)

        g, f = self._group("Point d'injection")
        row = QtWidgets.QHBoxLayout()
        b = QtWidgets.QPushButton("Placer le point d'injection")
        b.clicked.connect(self.start_tube)
        row.addWidget(b)
        b2 = QtWidgets.QPushButton("Retirer")
        b2.clicked.connect(self.clear_tube)
        row.addWidget(b2)
        f.addRow(row)
        self.tube_info = QtWidgets.QLabel("aucun")
        f.addRow(self.tube_info)

        for title, items in GROUPS:
            g, f = self._group(title, collapsed=title not in ("Moule", "Air sous pression"))
            for key, lab, typ in items:
                w = self._field(key, typ)
                self.fields[key] = w
                if typ == "b":
                    f.addRow(w)
                else:
                    f.addRow(lab, w)
            if title == "Air sous pression":
                self.air_auto = QtWidgets.QCheckBox("hauteur auto (milieu de la cavité)")
                self.air_auto.setChecked(True)
                self.air_z = self._num(100.0)
                self.air_z.setEnabled(False)
                self.air_auto.toggled.connect(lambda on: self.air_z.setEnabled(not on))
                f.addRow("Hauteur depuis le bas du moule (mm)", self.air_z)
                f.addRow(self.air_auto)

        g, f = self._group("Calcul")
        self.pas = QtWidgets.QDoubleSpinBox(decimals=2, minimum=0.2, maximum=2.0, singleStep=0.1, value=0.5)
        f.addRow("Pas de grille (mm)", self.pas)
        self.surfaces = QtWidgets.QComboBox()
        self.surfaces.addItems(["facettes", "nurbs", "nurbs-integral"])
        self.surfaces.setCurrentText("nurbs")
        self.surfaces.setToolTip("facettes : surfaces à facettes ; nurbs : peau et cavité en vraies surfaces "
                                 "lisses, extérieur à facettes avec congés ; nurbs-integral : tout en NURBS "
                                 "(expérimental, congés coque/plaque souvent refusés)")
        f.addRow("Surfaces organiques", self.surfaces)
        self.nfaces = QtWidgets.QSpinBox(minimum=5000, maximum=500000, singleStep=10000, value=40000)
        f.addRow("Faces des surfaces organiques (facettes)", self.nfaces)
        row = QtWidgets.QHBoxLayout()
        self.out_dir = QtWidgets.QLineEdit(str(ROOT / "sortie" / "moule"))
        row.addWidget(self.out_dir, 1)
        bb = QtWidgets.QPushButton("…")
        bb.clicked.connect(self.pick_out_dir)
        row.addWidget(bb)
        f.addRow("Dossier de sortie", row)
        row = QtWidgets.QHBoxLayout()
        self.btn_run = QtWidgets.QPushButton("Générer moignon + moule")
        self.btn_run.setStyleSheet("font-weight:bold;padding:6px")
        self.btn_run.clicked.connect(self.run_mold)
        row.addWidget(self.btn_run, 1)
        self.btn_cancel = QtWidgets.QPushButton("Annuler")
        self.btn_cancel.setEnabled(False)
        self.btn_cancel.clicked.connect(self.cancel_run)
        row.addWidget(self.btn_cancel)
        f.addRow(row)
        self.progress = QtWidgets.QProgressBar()
        f.addRow(self.progress)
        self.btn_open_dir = QtWidgets.QPushButton("Ouvrir le dossier des résultats")
        self.btn_open_dir.setEnabled(False)
        self.btn_open_dir.clicked.connect(lambda: os.startfile(self.result_dir) if self.result_dir else None)
        f.addRow(self.btn_open_dir)
        self.summary = QtWidgets.QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
        f.addRow(self.summary)
        self.log = QtWidgets.QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(3000)
        self.log.setMinimumHeight(140)
        self.log.setStyleSheet("font-family:Consolas,monospace;font-size:9pt")
        lv.addWidget(self.log)
        self.form.addStretch(1)

    def _group(self, title, collapsed=False):
        box = QtWidgets.QGroupBox(title)
        box.setCheckable(True)
        box.setChecked(not collapsed)
        content = QtWidgets.QWidget()
        f = QtWidgets.QFormLayout(content)
        f.setContentsMargins(4, 2, 4, 2)
        lay = QtWidgets.QVBoxLayout(box)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(content)
        content.setVisible(not collapsed)
        box.toggled.connect(content.setVisible)
        self.form.addWidget(box)
        return box, f

    def _num(self, v, dec=2):
        w = QtWidgets.QDoubleSpinBox(decimals=dec, minimum=-1e5, maximum=1e5, singleStep=0.5)
        w.setValue(float(v))
        return w

    def _field(self, key, typ):
        v = DEFAULTS.get(key)
        if typ == "b":
            w = QtWidgets.QCheckBox(dict((k, l) for _, it in GROUPS for k, l, _t in it)[key])
            w.setChecked(bool(v))
        elif typ == "t":
            w = QtWidgets.QLineEdit(str(v))
        elif isinstance(typ, tuple):
            w = QtWidgets.QComboBox()
            w.addItems(typ[1])
            w.setCurrentText(str(v))
        else:
            w = self._num(0 if v is None else v)
        if key in ("partOffset",):
            w.valueChanged.connect(self.schedule_preview)
        if key in ("baseH",):
            w.valueChanged.connect(self.schedule_preview)
        return w

    def _get(self, key):
        w = self.fields[key]
        if isinstance(w, QtWidgets.QCheckBox):
            return 1 if w.isChecked() else 0
        if isinstance(w, QtWidgets.QLineEdit):
            return w.text()
        if isinstance(w, QtWidgets.QComboBox):
            return w.currentText()
        return float(w.value())

    def _set(self, key, v):
        w = self.fields.get(key)
        if w is None:
            return
        if isinstance(w, QtWidgets.QCheckBox):
            w.setChecked(bool(v))
        elif isinstance(w, QtWidgets.QLineEdit):
            w.setText(str(v))
        elif isinstance(w, QtWidgets.QComboBox):
            w.setCurrentText(str(v))
        else:
            w.setValue(0 if v is None else float(v))

    def say(self, msg):
        self.status.setText(msg)

    # ------------------------------------------------------------------ fichier
    def open_file(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Moignon", "", "STEP / STL (*.step *.stp *.stl)")
        if p:
            self.load(p)

    def load(self, path, after=None):
        self.path = path
        self.say(f"Lecture de {Path(path).name}… (la première lecture d'un STEP peut prendre une minute)")
        self.file_info.setText(Path(path).name)
        self.setEnabled(False)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        self._th = QtCore.QThread(self)
        self._wk = LoadWorker(path)
        self._wk.moveToThread(self._th)
        self._th.started.connect(self._wk.run)
        self._wk.done.connect(lambda V, F: self._loaded(V, F, after))
        self._wk.failed.connect(self._load_failed)
        self._wk.done.connect(self._th.quit)
        self._wk.failed.connect(self._th.quit)
        self._th.start()

    def _load_failed(self, msg):
        QtWidgets.QApplication.restoreOverrideCursor()
        self.setEnabled(True)
        self.say("Échec de la lecture.")
        QtWidgets.QMessageBox.critical(self, "Lecture", msg)

    def _loaded(self, V, F, after):
        QtWidgets.QApplication.restoreOverrideCursor()
        self.setEnabled(True)
        self.V0, self.F = V, F
        self.reorient(self.axis.currentText())
        nb = len(F)
        self.file_info.setText(f"{Path(self.path).name} — {nb:,} triangles, {len(V):,} sommets")
        if after:
            after()

    def reorient(self, axe=None, keep=False):
        """Applique l'axe vertical choisi ; les zones et le point d'injection (liés au repère) sont effacés."""
        if self.V0 is None:
            return
        self.V = orient_up(self.V0, axe or self.axis.currentText())
        self.G = Z.build_graph(self.V, self.F)
        z0, z1 = float(self.V[:, 2].min()), float(self.V[:, 2].max())
        self.zcut.blockSignals(True)
        self.zcut.setRange(z0 + 0.5, z1 - 0.5)
        self.zcut.setValue(z0 + 0.15 * (z1 - z0))
        self.zcut.blockSignals(False)
        self._zcut_to_slider()
        self.zones, self.tube, self.cur_pts, self.cur_path, self.mode = [], None, [], None, None
        self.zone_list.clear()
        self.tube_info.setText("aucun")
        self.plotter.clear()
        self.plotter.add_axes()
        self.skin = _poly(self.V, self.F)
        self.refresh_skin()
        self.plotter.reset_camera()
        self.update_preview()
        self.say("Clic gauche + glisser : tourner ; molette : zoom ; clic droit : placer un point (zones, injection).")

    # ------------------------------------------------------------------ coupe / plan de joint
    def _slider_to_zcut(self, v):
        lo, hi = self.zcut.minimum(), self.zcut.maximum()
        self.zcut.setValue(lo + (hi - lo) * v / 1000)

    def _zcut_to_slider(self):
        lo, hi = self.zcut.minimum(), self.zcut.maximum()
        self.zcut_slider.blockSignals(True)
        self.zcut_slider.setValue(int(1000 * (self.zcut.value() - lo) / max(hi - lo, 1e-9)))
        self.zcut_slider.blockSignals(False)

    def _zcut_changed(self, _v):
        self._zcut_to_slider()
        self.schedule_preview()

    def schedule_preview(self, *_):
        self._preview_timer.start()

    def update_preview(self):
        if self.V is None:
            return
        zc = self.zcut.value()
        lo, hi = self.V.min(0), self.V.max(0)
        size = float(np.max(hi[:2] - lo[:2])) * 1.4
        c = (lo + hi) / 2
        for n in ("cut_plane", "cut_line", "joint_plane", "support"):
            self.plotter.remove_actor(n)
        try:
            info = section_info(self.V, self.F, zc)
        except Exception:      # noqa: BLE001
            info = None
        self.info = info
        if info is None:
            self.cut_info.setText("Pas de section à cette hauteur.")
            self.refresh_layers()
            return
        pl = pv.Plane(center=(c[0], c[1], zc), direction=(0, 0, 1), i_size=size, j_size=size)
        self.plotter.add_mesh(pl, name="cut_plane", color="#e07b39", opacity=0.25)
        P = np.c_[info["poly"], np.full(len(info["poly"]), zc)]
        self.plotter.add_lines(np.repeat(np.vstack([P, P[:1]]), 2, axis=0)[1:-1], color="#c0392b", width=3,
                               name="cut_line")
        # support (aperçu) : section extrudée vers le bas
        H = self._get("baseH")
        sup = pv.PolyData(np.vstack([P, P - [0, 0, H]]))
        n = len(P)
        faces = np.hstack([[4, k, (k + 1) % n, n + (k + 1) % n, n + k] for k in range(n)])
        sup.faces = faces
        self.plotter.add_mesh(sup, name="support", color="#d9c3a5", opacity=0.6)
        p = dict(DEFAULTS)
        p.update(zCut=zc, partAngle=None if self.part_auto.isChecked() else self.part_angle.value(),
                 partOffset=self._get("partOffset"), baseH=H)
        fr = MoldFrame(info, p)
        if self.part_auto.isChecked():
            self.part_angle.blockSignals(True)
            self.part_angle.setValue(fr.angle)
            self.part_angle.blockSignals(False)
        o = np.r_[fr.bwd([[0, 0, 0]])[0][:2], 0]
        zmid = (zc - H + hi[2]) / 2
        jp = pv.Plane(center=(o[0], o[1], zmid), direction=(fr.n[0], fr.n[1], 0), i_size=hi[2] - zc + H + 20,
                      j_size=size)
        self.plotter.add_mesh(jp, name="joint_plane", color="#2e86de", opacity=0.22)
        self.cut_info.setText(f"Section : {info['area']:.0f} mm², {info['nLoops']} contour(s) ; "
                              f"plan de joint à {fr.angle:.2f}° ; fond du moule à z = {fr.zb:.1f}")
        self.refresh_layers()

    # ------------------------------------------------------------------ zones
    def refresh_skin(self, *_):
        if self.V is None:
            return
        T, _ = Z.thickness_field(self.V, self.F, self.liner.value(), self.zones, G=self.G, log=lambda *a: None)
        self.skin["epaisseur"] = T
        if self.layer_boxes["carte"].isChecked() or self.zones:
            self.plotter.add_mesh(self.skin, name="peau", scalars="epaisseur", cmap="viridis", smooth_shading=True,
                                  clim=[self.liner.value(), max(self.liner.value() + 0.5, float(T.max()))],
                                  scalar_bar_args={"title": "Silicone (mm)"})
        else:
            self.plotter.add_mesh(self.skin, name="peau", color="#d9c3a5", smooth_shading=True,
                                  show_scalar_bar=False)
        self._draw_marks()
        self.refresh_layers()

    def _draw_marks(self):
        for n in ("pts", "trace", "tube"):
            self.plotter.remove_actor(n)
        if self.cur_pts:
            self.plotter.add_points(np.array(self.cur_pts), name="pts", color="red", point_size=12,
                                    render_points_as_spheres=True)
        if self.cur_path is not None:
            P = self.V[np.r_[self.cur_path, self.cur_path[0]]]
            self.plotter.add_lines(np.repeat(P, 2, axis=0)[1:-1], color="red", width=4, name="trace")
        if self.tube is not None:
            self.plotter.add_mesh(pv.Sphere(radius=2.5, center=self.tube), name="tube", color="#8e44ad")

    def start_zone(self):
        if self.V is None:
            return
        self.mode, self.cur_pts, self.cur_path, self.cur_lab = "zone", [], None, None
        self.btn_close.setEnabled(True)
        self.say("Zone : clic droit pour poser les points de la courbe fermée, puis « Fermer le tracé ».")
        self._draw_marks()

    def undo_point(self):
        if self.mode == "region":
            self.mode, self.cur_path, self.cur_lab = "zone", None, None
        elif self.cur_pts:
            self.cur_pts.pop()
        self._draw_marks()

    def close_zone(self):
        if len(self.cur_pts) < 3:
            self.say("Il faut au moins 3 points.")
            return
        idx = Z.nearest_vertices(self.V, self.cur_pts)
        try:
            path = Z.closed_path(self.G, idx)
        except ValueError as e:
            self.say(str(e))
            return
        bar = np.zeros(len(self.V), bool)
        bar[path] = True
        lab, sizes, bar = Z.regions(self.G, bar)
        self.cur_path, self.cur_lab, self.mode = path, lab, "region"
        self.btn_close.setEnabled(False)
        self.say(f"Tracé fermé ({len(sizes)} régions) : clic droit dans la région à épaissir.")
        self._draw_marks()

    def delete_zone(self):
        r = self.zone_list.currentRow()
        if 0 <= r < len(self.zones):
            del self.zones[r]
            self.zone_list.takeItem(r)
            self.refresh_skin()

    def _add_zone_item(self, z):
        self.zone_list.addItem(f"{z['thick']:.1f} mm — {len(z['points'])} points — transition "
                               f"{'auto' if not z.get('falloff') else z['falloff']}")

    # ------------------------------------------------------------------ injection
    def start_tube(self):
        if self.V is None:
            return
        self.mode = "tube"
        self.say("Injection : clic droit sur la peau à l'endroit du point d'injection.")

    def clear_tube(self):
        self.tube = None
        self.tube_info.setText("aucun")
        self._draw_marks()

    # ------------------------------------------------------------------ clic droit
    def on_right_click(self, pos):
        if self.V is None or self.mode is None or pos is None:
            return
        p = np.asarray(pos, float)
        i = int(Z.nearest_vertices(self.V, [p])[0])
        if np.linalg.norm(self.V[i] - p) > 5:      # clic hors de la peau
            return
        q = self.V[i].tolist()
        if self.mode == "zone":
            self.cur_pts.append(q)
        elif self.mode == "region":
            if self.cur_lab[i] < 0:
                return
            z = {"points": self.cur_pts, "thick": self.zone_thick.value(), "falloff": 0, "select": [q]}
            self.zones.append(z)
            self._add_zone_item(z)
            self.mode, self.cur_pts, self.cur_path, self.cur_lab = None, [], None, None
            self.say(f"Zone ajoutée ({z['thick']} mm).")
            self.refresh_skin()
            return
        elif self.mode == "tube":
            self.tube = q
            self.tube_info.setText("({:.1f}, {:.1f}, {:.1f})".format(*q))
            self.mode = None
            self.say("Point d'injection placé.")
        self._draw_marks()

    # ------------------------------------------------------------------ couches
    def refresh_layers(self, *_):
        vis = {k: cb.isChecked() for k, cb in self.layer_boxes.items()}
        acts = self.plotter.renderer.actors
        for name, key in [("peau", "peau"), ("pts", "peau"), ("trace", "peau"), ("tube", "peau"),
                          ("cut_plane", "coupe"), ("cut_line", "coupe"), ("support", "coupe"),
                          ("joint_plane", "joint")] + [(k, k) for k, _, _ in PIECES]:
            if name in acts:
                acts[name].SetVisibility(vis.get(key, True))
        self.plotter.render()

    # ------------------------------------------------------------------ projet
    def collect(self):
        params = {k: self._get(k) for _, it in GROUPS for k, _, _ in it}
        if not params.get("tubeSupportW"):
            params["tubeSupportW"] = None
        params.update(zCut=self.zcut.value(), liner=self.liner.value(),
                      partAngle=None if self.part_auto.isChecked() else self.part_angle.value(),
                      airZ=None if self.air_auto.isChecked() else self.air_z.value())
        return dict(entree=self.path, axe=self.axis.currentText(), params=params, zones=self.zones,
                    tubes=[self.tube] if self.tube is not None else [], pas=self.pas.value(),
                    faces_organiques=self.nfaces.value(), surfaces=self.surfaces.currentText(),
                    sortie=self.out_dir.text())

    def save_project(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Enregistrer le projet", str(ROOT / "projet.json"),
                                                     "Projet (*.json)")
        if p:
            Path(p).write_text(json.dumps(self.collect(), indent=2, ensure_ascii=False), encoding="utf-8")
            self.say(f"Projet enregistré : {p}")

    def load_project(self):
        p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Ouvrir un projet", str(ROOT), "Projet (*.json)")
        if not p:
            return
        cfg = json.loads(Path(p).read_text(encoding="utf-8"))

        def apply():
            prm = cfg.get("params", {})
            for k, v in prm.items():
                self._set(k, v)
            self.zcut.setValue(prm.get("zCut", self.zcut.value()))
            self.liner.setValue(prm.get("liner", self.liner.value()))
            self.part_auto.setChecked(prm.get("partAngle") is None)
            if prm.get("partAngle") is not None:
                self.part_angle.setValue(prm["partAngle"])
            self.air_auto.setChecked(prm.get("airZ") is None)
            if prm.get("airZ") is not None:
                self.air_z.setValue(prm["airZ"])
            self.zones = cfg.get("zones", [])
            self.zone_list.clear()
            for z in self.zones:
                self._add_zone_item(z)
            t = cfg.get("tubes") or []
            self.tube = t[0] if t else None
            self.tube_info.setText("aucun" if self.tube is None else "({:.1f}, {:.1f}, {:.1f})".format(*self.tube))
            self.pas.setValue(cfg.get("pas", 0.5))
            self.nfaces.setValue(cfg.get("faces_organiques", 40000))
            self.surfaces.setCurrentText(cfg.get("surfaces", "nurbs"))
            if cfg.get("sortie"):
                self.out_dir.setText(cfg["sortie"])
            self.refresh_skin()
            self.update_preview()

        self.axis.blockSignals(True)
        self.axis.setCurrentText(cfg.get("axe", "Z"))
        self.axis.blockSignals(False)
        self.load(cfg["entree"], after=apply)

    def pick_out_dir(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Dossier de sortie", self.out_dir.text())
        if d:
            self.out_dir.setText(d)

    # ------------------------------------------------------------------ calcul
    def run_mold(self):
        if self.V is None:
            QtWidgets.QMessageBox.information(self, "Moule", "Ouvrir d'abord le moignon.")
            return
        if self.info is None:
            QtWidgets.QMessageBox.warning(self, "Moule", "Pas de section à la hauteur de coupe choisie.")
            return
        if self.proc is not None:
            return
        cfg = self.collect()
        out = Path(cfg["sortie"])
        out.mkdir(parents=True, exist_ok=True)
        cfg_path = out / "projet.json"
        cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        self.log.clear()
        self.progress.setValue(0)
        self.summary.setText("")
        self.proc = QtCore.QProcess(self)
        self.proc.setWorkingDirectory(str(ROOT))
        env = QtCore.QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read_proc)
        self.proc.finished.connect(self._proc_done)
        exe = Path(sys.executable)
        if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
            exe = exe.parent / "python.exe"      # pythonw n'a pas de sortie : le journal serait vide
        self.proc.start(str(exe), ["-u", "-m", "moule_manchon", "moule", cfg["entree"], "-o", str(out),
                                   "--config", str(cfg_path)])
        self.t_start = time.time()
        self.result_dir = str(out)
        self.btn_run.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self._tick = QtCore.QTimer(self, interval=1000, timeout=self._update_clock)
        self._tick.start()
        self.say("Génération en cours (plusieurs minutes)…")

    def _update_clock(self):
        s = int(time.time() - self.t_start)
        self.progress.setFormat(f"%p %  —  {s // 60} min {s % 60:02d} s")

    def _read_proc(self):
        txt = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        for line in txt.splitlines():
            if not line.strip() or line.startswith("**") or "Statistics" in line or "WorkSession" in line \
                    or "Transfer" in line or "ents)" in line:
                continue
            self.log.appendPlainText(line)
            for key, frac in MILESTONES:
                if key in line:
                    self.progress.setValue(max(self.progress.value(), int(frac * 100)))

    def cancel_run(self):
        if self.proc is not None:
            self.proc.kill()
            self.log.appendPlainText("— calcul annulé —")

    def _proc_done(self, code, _status):
        self._tick.stop()
        ok = code == 0
        self.proc = None
        self.btn_run.setEnabled(True)
        self.btn_cancel.setEnabled(False)
        if not ok:
            self.say("Échec ou annulation : voir le journal.")
            return
        self.progress.setValue(100)
        self.btn_open_dir.setEnabled(True)
        rep = json.loads((Path(self.result_dir) / "rapport.json").read_text(encoding="utf-8"))
        d = rep["dimensions_mm"]
        e = rep["epaisseur_silicone_ecart"]
        valid = all(v["valide_occ"] and v["solides"] == 1 for v in rep["pieces"].values())
        lines = [f"<b>{'Pièces valides' if valid else 'ATTENTION : pièce invalide'}</b>",
                 f"Moule : {d[0]:.1f} × {d[1]:.1f} × {d[2]:.1f} mm, {rep['vis']} vis",
                 f"Silicone : {rep['silicone_cm3']:.1f} cm³, épaisseur réelle ≥ consigne {e['min']:+.3f} mm",
                 f"Coque au plus mince : {rep['coque_min_mm']:.2f} mm"]
        for k, v in rep["pieces"].items():
            lines.append(f"{k} : {v['volume_cm3']:.1f} cm³, {'valide' if v['valide_occ'] else 'INVALIDE'}")
        for w in rep.get("avertissements", []):
            lines.append(f"<span style='color:#b03a2e'>{w}</span>")
        self.summary.setText("<br>".join(lines))
        self.say(f"Moule généré en {rep['duree_totale_s'] / 60:.1f} min — fichiers dans {self.result_dir}")
        self.show_results()

    def show_results(self, *_):
        if not self.result_dir:
            return
        gap = 40 if self.explode.isChecked() else 0
        any_ = False
        for key, label, color in PIECES:
            f = Path(self.result_dir) / f"{key}.stl"
            if not f.exists():
                continue
            m = pv.read(str(f))
            if key == "moule_final_A":
                m = m.translate((gap, 0, 0))
            elif key == "moule_final_B":
                m = m.translate((-gap, 0, 0))
            self.plotter.add_mesh(m, name=key, color=color, smooth_shading=True, split_sharp_edges=True)
            any_ = True
        if any_:
            for k in ("peau", "coupe", "joint"):
                self.layer_boxes[k].setChecked(False)
            self.refresh_layers()
            self.plotter.reset_camera()


def main():
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName("Moule de manchon")
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1 and Path(sys.argv[1]).exists():
        w.load(sys.argv[1])
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
