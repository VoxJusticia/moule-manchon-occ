"""Interface graphique (Qt + vue 3D pyvista).

    python -m morpheus.app

Panneau de paramètres à gauche (mêmes groupes que l'outil web), vue 3D à droite.
Le calcul du moule tourne dans un processus séparé (python -m morpheus moule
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

from scipy.spatial import cKDTree
import vtk

from . import aide, chemins, liens
from . import zones as Z
from .moule import DEFAULTS, MoldFrame, section_info, ergot_feet, ergot_joint_check
from .pipeline import load_skin, orient_up

ROOT = Path(__file__).resolve().parent.parent

# (identifiant, titre, paramètres) ; paramètre : (clé, libellé, type) ; type : "f" nombre, "t" texte,
# "b" case, ("c", [choix]) liste
GROUPS = [
    ("support", "Moule moignon (support)", [
        ("baseH", "Hauteur du support (mm)", "f"),
        ("ergAngles", "Ergots : angles (°)", "t"),
        ("ergW", "Largeur ergot (mm)", "f"),
        ("ergDepth", "Saillie ergot (mm)", "f"),
        ("ergH", "Hauteur ergot (mm)", "f"),
        ("ergZ", "Ergot : hauteur depuis le bas (mm)", "f"),
        ("ergClear", "Jeu ergot / poche (mm par face)", "f"),
        ("ergFillet", "Congé du pied des ergots (mm)", "f"),
        ("baseClear", "Jeu support / logement (mm par face)", "f"),
        ("drainOn", "Rainure de drain", "b"),
        ("drainAngle", "Drain : angle (°)", "f"),
        ("drainD", "Drain : Ø (mm)", "f"),
        ("drainDepth", "Drain : profondeur dans le support (mm)", "f"),
    ]),
    ("moule", "Moule", [
        ("shell", "Épaisseur de coque (mm)", "f"),
        ("ringExtra", "Paroi du support : dépassement de la coque (mm)", "f"),
        ("partOffset", "Plan de joint : décalage (mm)", "f"),
    ]),
    ("injection", "Injection", [
        ("tubeID", "Tube : Ø intérieur (mm)", "f"),
        ("tubeOD", "Tube : Ø extérieur (mm)", "f"),
        ("tubeExt", "Tube : dépassement hors cadre (mm)", "f"),
        ("tubeSupport", "Renfort à 45° sous le tube", "b"),
        ("tubeFree", "Renfort : longueur libre au bout (mm)", "f"),
        ("tubeSupportW", "Renfort : largeur (mm, 0 = Ø ext. du tube)", "f"),
    ]),
    ("air", "Air sous pression (un trou par demi-moule)", [
        ("airD", "Trous d'air : Ø (mm)", "f"),
    ]),
    ("vis", "Vis d'assemblage", [
        ("boltD", "Ø des trous (mm)", "f"),
        ("boltMode", "Répartition", ("c", ["pas", "nombre"])),
        ("boltPitch", "Pas entre trous (mm)", "f"),
        ("boltN", "Nombre de trous", "f"),
        ("boltOffset", "Distance bord du trou / coque (mm)", "f"),
        ("pinOn", "Trous d'angle", "b"),
        ("pinD", "Trous d'angle : Ø (mm)", "f"),
        ("pinInset", "Trous d'angle : retrait en haut (mm)", "f"),
    ]),
    ("cadre", "Cadre et plaque de joint", [
        ("plateT", "Plaque de joint (mm / demi-moule)", "f"),
        ("bottomT", "Fond (mm)", "f"),
        ("frameWall", "Cadre (poignées) : épaisseur (mm)", "f"),
        ("frameLip", "Cadre : rebord de prise (mm)", "f"),
        ("frameGap", "Jeu coque / cadre (mm)", "f"),
        ("sideMargin", "Marge latérale (mm)", "f"),
        ("topMargin", "Marge en haut (mm)", "f"),
    ]),
    ("conges", "Congés", [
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

# parties du moule activables : identifiant -> (cochée par défaut, indispensable pour générer)
OPTIONS = {"support": (True, True), "injection": (True, False), "air": (False, False), "vis": (True, False),
           "cadre": (True, True), "conges": (True, False)}

SIGNED = {"partOffset", "drainAngle"}     # seules valeurs pouvant être négatives

PIECES = [("moule_moignon", "Noyau", "#d9c3a5"), ("moule_final_A", "Demi-moule A", "#9fb8d6"),
          ("moule_final_B", "Demi-moule B", "#b9d6a8"), ("liner", "Liner (silicone)", "#e8a0b4")]


ICON_PNG = Path(__file__).resolve().parent / "icone_main.png"


def make_icon():
    """Icône de l'application : deux demi-moules et le liner (image icone_main.png, 512 px)."""
    icon = QtGui.QIcon()
    src = QtGui.QPixmap(str(ICON_PNG))
    for n in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(src.scaled(n, n, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
    return icon


def _poly(V, F):
    return pv.PolyData(np.asarray(V, float), np.hstack([np.full((len(F), 1), 3), F]).ravel())


class Section(QtWidgets.QFrame):
    """Groupe de paramètres : flèche pour replier ; case facultative pour activer la partie du moule.
    Partie décochée : réglages grisés (conservés) et partie absente du moule."""

    def __init__(self, title, collapsed=False, toggle=None):
        super().__init__()
        self.title = title
        self.setFrameShape(QtWidgets.QFrame.StyledPanel)
        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(4, 2, 4, 4)
        v.setSpacing(2)
        head = QtWidgets.QHBoxLayout()
        head.setSpacing(2)
        self.arrow = QtWidgets.QToolButton(autoRaise=True)
        self.arrow.setToolTip("Replier / déplier")
        self.arrow.clicked.connect(lambda: self.set_collapsed(self.content.isVisible()))
        head.addWidget(self.arrow)
        font = self.font()
        font.setBold(True)
        if toggle is None:
            self.check = None
            lab = QtWidgets.QToolButton(text=title, autoRaise=True)
            lab.setFont(font)
            lab.clicked.connect(lambda: self.set_collapsed(self.content.isVisible()))
            head.addWidget(lab)
        else:
            self.check = QtWidgets.QCheckBox(title)
            self.check.setFont(font)
            self.check.setChecked(bool(toggle))
            self.check.setToolTip("Cochée : cette partie fait partie du moule")
            head.addWidget(self.check)
        head.addStretch(1)
        v.addLayout(head)
        self.content = QtWidgets.QWidget()
        self.form = QtWidgets.QFormLayout(self.content)
        self.form.setContentsMargins(4, 0, 2, 2)
        v.addWidget(self.content)
        if self.check is not None:
            self.check.toggled.connect(self.content.setEnabled)
            self.content.setEnabled(self.check.isChecked())
        self.set_collapsed(collapsed)

    def set_collapsed(self, c):
        self.content.setVisible(not c)
        self.arrow.setArrowType(QtCore.Qt.RightArrow if c else QtCore.Qt.DownArrow)

    def enabled(self):
        return self.check is None or self.check.isChecked()

    def set_enabled(self, on):
        if self.check is not None:
            self.check.setChecked(bool(on))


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
        from . import __version__
        self.setWindowTitle(f"Morpheus — v{__version__}")
        self.resize(1500, 950)
        self.path = None
        self.V0 = self.F = self.V = None
        self.G = None
        self.zones = []          # {points, thick, falloff, select}
        self.zone_paths = []     # contour (indices de sommets) de chaque zone, pour l'affichage
        self.T = None            # épaisseur de silicone par sommet (carte)
        self.kd = self.vn = None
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
        self._thick_timer = QtCore.QTimer(self, singleShot=True, interval=400, timeout=self.recompute_thickness)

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
            # « Plan de coupe » (plan, support et ergots en aperçu) caché au départ : seule la pièce est affichée
            cb.setChecked(key not in ("carte", "liner", "coupe"))
            cb.toggled.connect(self.refresh_skin if key == "carte" else self.refresh_layers)
            bar.addWidget(cb)
            self.layer_boxes[key] = cb
        self.shadows = QtWidgets.QCheckBox("Ombres")
        self.shadows.setChecked(True)
        self.shadows.toggled.connect(self.setup_lights)
        bar.addWidget(self.shadows)
        self.explode = QtWidgets.QCheckBox("Écarter")
        self.explode.toggled.connect(self.show_results)
        bar.addWidget(self.explode)
        bar.addStretch(1)
        rv.addLayout(bar)
        self.plotter = QtInteractor(right)
        self.plotter.set_background("#f4f5f7")
        self.plotter.add_axes()
        self.setup_lights()
        rv.addWidget(self.plotter.interactor, 1)
        self.status = QtWidgets.QLabel("Ouvrir un STEP ou un STL du moignon.")
        self.status.setStyleSheet("padding:4px")
        rv.addWidget(self.status)
        split.addWidget(right)
        split.setSizes([430, 1070])
        # placement des points : clic gauche SANS glisser (glisser = tourner la vue)
        self._press = None
        self.picker = vtk.vtkCellPicker()
        self.picker.SetTolerance(0.0005)
        self.picker.PickFromListOn()
        # (le relâchement est avalé par l'interacteur VTK : pyvista l'écoute sur le style d'interaction)
        self.plotter.iren.add_observer("LeftButtonPressEvent", self._on_press)
        self.plotter.iren.add_observer("LeftButtonReleaseEvent", self._on_release)

        # --- groupes de paramètres
        self.fields = {}
        self.sections = {}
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
        f.addRow("Hauteur de coupe (mm)", self._with_help(self.zcut, "zCut"))
        f.addRow(self.zcut_slider)
        self.part_auto = QtWidgets.QCheckBox("auto (inclinaison du moignon + 90°)")
        self.part_auto.setChecked(True)
        self.part_angle = QtWidgets.QDoubleSpinBox(decimals=3, minimum=-360, maximum=360, singleStep=1)
        self.part_angle.setEnabled(False)
        self.part_auto.toggled.connect(lambda on: (self.part_angle.setEnabled(not on), self.schedule_preview()))
        self.part_angle.valueChanged.connect(self.schedule_preview)
        f.addRow("Plan de joint : angle (°)", self._with_help(self.part_angle, "partAngle"))
        f.addRow(self.part_auto)
        self.cut_info = QtWidgets.QLabel("")
        self.cut_info.setWordWrap(True)
        f.addRow(self.cut_info)

        g, f = self._group("Silicone")
        self.liner = self._num(DEFAULTS["liner"])
        self.liner.setMinimum(0.1)
        self.liner.valueChanged.connect(self.schedule_thickness)
        f.addRow("Épaisseur de base (mm)", self._with_help(self.liner, "liner"))
        self.zone_thick = self._num(6.0)
        self.zone_thick.setMinimum(0.1)
        self.zone_thick.setToolTip("Épaisseur de la zone sélectionnée dans la liste, ou de la prochaine zone")
        self.zone_thick.valueChanged.connect(self._zone_thick_changed)
        f.addRow("Épaisseur de la zone (mm)", self._with_help(self.zone_thick, "zoneThick"))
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
        self.zone_hint = QtWidgets.QLabel("")
        self.zone_hint.setWordWrap(True)
        self.zone_hint.setStyleSheet("color:#c0392b")
        f.addRow(self.zone_hint)
        self.zone_list = QtWidgets.QListWidget()
        self.zone_list.setMaximumHeight(110)
        self.zone_list.currentRowChanged.connect(self._zone_selected)
        f.addRow(self.zone_list)
        bz = QtWidgets.QPushButton("Supprimer la zone sélectionnée")
        bz.clicked.connect(self.delete_zone)
        f.addRow(bz)

        for gid, title, items in GROUPS:
            on, _req = OPTIONS.get(gid, (None, False))
            g, f = self._group(title, collapsed=gid not in ("moule", "injection"), toggle=on, gid=gid)
            if gid == "injection":
                row = QtWidgets.QHBoxLayout()
                b = QtWidgets.QPushButton("Placer le point d'injection")
                b.clicked.connect(self.start_tube)
                row.addWidget(b)
                b2 = QtWidgets.QPushButton("Retirer")
                b2.clicked.connect(self.clear_tube)
                row.addWidget(b2)
                f.addRow(row)
                self.tube_info = QtWidgets.QLabel("aucun")
                f.addRow("Point d'injection", self.tube_info)
            for key, lab, typ in items:
                w = self._field(key, typ)
                self.fields[key] = w
                if typ == "b":
                    f.addRow(self._with_help(w, key))
                else:
                    f.addRow(lab, self._with_help(w, key))
            if gid == "air":
                self.air_auto = QtWidgets.QCheckBox("hauteur auto (milieu de la cavité)")
                self.air_auto.setChecked(True)
                self.air_z = self._num(100.0)
                self.air_z.setEnabled(False)
                self.air_auto.toggled.connect(lambda on: self.air_z.setEnabled(not on))
                f.addRow("Hauteur depuis le bas du moule (mm)", self._with_help(self.air_z, "airZ"))
                f.addRow(self.air_auto)

        g, f = self._group("Calcul")
        self.pas = QtWidgets.QDoubleSpinBox(decimals=2, minimum=0.2, maximum=2.0, singleStep=0.1, value=0.5)
        f.addRow("Pas de grille (mm)", self._with_help(self.pas, "pas"))
        self.surfaces = QtWidgets.QComboBox()
        self.surfaces.addItems(["facettes", "nurbs", "nurbs-integral"])
        self.surfaces.setCurrentText("nurbs")
        self.surfaces.setToolTip("facettes : surfaces à facettes ; nurbs : peau et cavité en vraies surfaces "
                                 "lisses, extérieur à facettes avec congés ; nurbs-integral : tout en NURBS "
                                 "(expérimental, congés coque/plaque souvent refusés)")
        f.addRow("Surfaces organiques", self._with_help(self.surfaces, "surfaces"))
        self.nfaces = QtWidgets.QSpinBox(minimum=5000, maximum=500000, singleStep=10000, value=40000)
        f.addRow("Faces des surfaces organiques (facettes)", self._with_help(self.nfaces, "nfaces"))
        self.use_gpu = QtWidgets.QCheckBox("Utiliser la carte graphique (NVIDIA) si disponible")
        self.use_gpu.setChecked(True)
        self.use_gpu.setToolTip("Accélère les calculs de distance (congés, épaisseurs). Sans carte NVIDIA ou sans "
                                "CuPy installé, le calcul se fait sur tous les cœurs du processeur.")
        f.addRow(self.use_gpu)
        self.uniform = QtWidgets.QCheckBox("Coque à facettes en triangles uniformes (expérimental)")
        self.uniform.setToolTip("Triangles réguliers, plus simples à reprendre dans Fusion ou un autre logiciel de CAO. "
                                "À l'essai : assemblage parfois beaucoup plus long et coque amincie de quelques "
                                "centièmes de mm.")
        f.addRow(self.uniform)
        self.gpu_info = QtWidgets.QLabel("")
        self.gpu_info.setWordWrap(True)
        f.addRow(self.gpu_info)
        QtCore.QTimer.singleShot(0, self._detect_gpu)
        row = QtWidgets.QHBoxLayout()
        self.out_dir = QtWidgets.QLineEdit(str(chemins.dossier_resultats() / "moule"))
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
        self.run_hint = QtWidgets.QLabel("")
        self.run_hint.setWordWrap(True)
        self.run_hint.setStyleSheet("color:#b03a2e")
        f.addRow(self.run_hint)
        self.progress = QtWidgets.QProgressBar()
        f.addRow(self.progress)
        self.btn_open_dir = QtWidgets.QPushButton("Ouvrir le dossier des résultats")
        self.btn_open_dir.setEnabled(False)
        self.btn_open_dir.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(
            QtCore.QUrl.fromLocalFile(self.result_dir)) if self.result_dir else None)
        f.addRow(self.btn_open_dir)
        # envoi des pièces vers une autre appli compatible (fiches de liens.py), si elle est installée
        self.btn_send = QtWidgets.QPushButton("Envoyer les pièces vers…")
        self.btn_send.setEnabled(False)
        self.btn_send.setToolTip("Ouvre le noyau, les deux demi-moules et le liner dans une autre appli")
        self._send_menu = QtWidgets.QMenu(self.btn_send)
        self.btn_send.clicked.connect(self._open_send_menu)
        f.addRow(self.btn_send)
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
        self.update_run_state()

    def setup_lights(self, *_):
        """Trois lumières liées à la caméra (face, haut-droite, contre-jour doux) ; ombres en option.
        L'éclairage par défaut de VTK laisse les faces dans l'axe trop sombres."""
        pl = self.plotter
        pl.remove_all_lights()
        pl.add_light(pv.Light(light_type="headlight", intensity=0.45))
        pl.add_light(pv.Light(position=(1, -0.6, 1.4), focal_point=(0, 0, 0), light_type="camera light",
                              intensity=0.75))
        pl.add_light(pv.Light(position=(-1, 0.5, -0.3), focal_point=(0, 0, 0), light_type="camera light",
                              intensity=0.25))
        # ombres : occlusion ambiante (creux et angles assombris). Les ombres portées de VTK cassent
        # l'affichage des lignes et des points : non utilisées.
        try:
            if self.shadows.isChecked():
                pl.enable_ssao(radius=12, bias=1.0, kernel_size=64, blur=True)
            else:
                pl.disable_ssao()
        except Exception:      # noqa: BLE001  (carte graphique sans SSAO : éclairage seul)
            pass
        pl.render()

    def _detect_gpu(self):
        from . import accel
        d = accel.describe()
        ok = d.startswith("GPU")
        self.use_gpu.setEnabled(ok)
        self.use_gpu.setChecked(ok)
        self.gpu_info.setText(f"Calcul : {d}" if ok else
                              f"Pas de carte graphique NVIDIA utilisable : calcul sur le processeur ({d}).")

    def _group(self, title, collapsed=False, toggle=None, gid=None):
        """Groupe repliable (flèche). toggle = None : toujours actif ; sinon case « activer cette partie »."""
        sec = Section(title, collapsed, toggle)
        if gid:
            self.sections[gid] = sec
        if sec.check is not None:
            sec.check.toggled.connect(self.update_run_state)
        self.form.addWidget(sec)
        return sec, sec.form

    def _on(self, gid):
        sec = self.sections.get(gid)
        return sec is None or sec.enabled()

    def _with_help(self, w, key):
        """Champ + bouton « ? » (schéma coté et explication du paramètre)."""
        if key not in aide.DOC:
            return w
        box = QtWidgets.QWidget()
        h = QtWidgets.QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        h.addWidget(w, 1)
        b = QtWidgets.QToolButton(text="?")
        b.setFixedSize(20, 20)
        b.setToolTip("Ce que règle ce paramètre (schéma coté)")
        b.setStyleSheet("QToolButton{border:1px solid #8a9bb0;border-radius:10px;font-weight:bold;color:#2f6db0;"
                        "background:#eef3fa} QToolButton:hover{background:#d6e4f5}")
        b.clicked.connect(lambda _=False, k=key: aide.show_help(self, k))
        h.addWidget(b)
        return box

    def update_run_state(self, *_):
        """« Générer » grisé tant qu'il manque quelque chose d'indispensable (raison affichée dessous)."""
        if not hasattr(self, "btn_run"):
            return
        manque = []
        if self.V is None:
            manque.append("ouvrir le moignon (STEP ou STL)")
        elif self.info is None:
            manque.append("choisir une hauteur de coupe qui coupe le moignon")
        for gid, (_on, req) in OPTIONS.items():
            if req and not self._on(gid):
                manque.append(f"cocher « {self.sections[gid].title} » (indispensable)")
        if self._on("injection") and self.tube is None:
            manque.append("placer le point d'injection (ou décocher « Injection »)")
        busy = self.proc is not None
        self.btn_run.setEnabled(not manque and not busy)
        txt = "" if busy or not manque else "Pour générer : " + " ; ".join(manque) + "."
        if not busy and not self._on("conges"):
            txt += ("<br>" if txt else "") + ("Attention, sans congés la coque s'amincit par endroits "
                                              "(1,5 mm mesuré à l'essai pour 3 mm demandés).")
        self.run_hint.setText(txt)
        self.btn_run.setToolTip(txt)

    def _num(self, v, dec=2, signed=False):
        w = QtWidgets.QDoubleSpinBox(decimals=dec, minimum=-1e5 if signed else 0.0, maximum=1e5, singleStep=0.5)
        w.setValue(float(v))
        return w

    def _field(self, key, typ):
        v = DEFAULTS.get(key)
        if typ == "b":
            w = QtWidgets.QCheckBox(dict((k, l) for _, _, it in GROUPS for k, l, _t in it)[key])
            w.setChecked(bool(v))
        elif typ == "t":
            w = QtWidgets.QLineEdit(str(v))
        elif isinstance(typ, tuple):
            w = QtWidgets.QComboBox()
            w.addItems(typ[1])
            w.setCurrentText(str(v))
        else:
            w = self._num(0 if v is None else v, signed=key in SIGNED)
        if key in ("partOffset",):
            w.valueChanged.connect(self.schedule_preview)
        if key in ("baseH", "ergAngles", "ergW", "ergDepth", "ergH", "ergZ", "ergClear", "baseClear"):
            (w.textChanged if isinstance(w, QtWidgets.QLineEdit) else w.valueChanged).connect(self.schedule_preview)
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
        # slots de la fenêtre (et non des lambdas) : Qt les exécute dans le fil principal ; une lambda
        # s'exécuterait dans le fil de lecture, où VTK et Qt plantent dès le premier affichage
        self._after = after
        self._wk.done.connect(self._loaded_slot)
        self._wk.failed.connect(self._load_failed)
        self._wk.done.connect(self._th.quit)
        self._wk.failed.connect(self._th.quit)
        self._th.start()

    @QtCore.Slot(object, object)
    def _loaded_slot(self, V, F):
        self._loaded(V, F, self._after)

    @QtCore.Slot(str)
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
        self.zones, self.zone_paths, self.tube, self.cur_pts, self.cur_path = [], [], None, [], None
        self._set_mode(None)
        self._rebuild_zone_list()
        self.tube_info.setText("aucun")
        self.update_run_state()
        self.plotter.clear()
        self.plotter.add_axes()
        self.setup_lights()
        self.skin = _poly(self.V, self.F)
        self.skin.compute_normals(cell_normals=False, inplace=True, auto_orient_normals=True)
        self.vn = np.asarray(self.skin.point_data["Normals"])
        self.kd = cKDTree(self.V)
        self.T = None
        self.refresh_skin()
        self.plotter.reset_camera()
        self.update_preview()
        self.say("Clic gauche + glisser : tourner ; molette : zoom. Pour placer un point (zone, injection) : "
                 "choisir l'action, puis clic gauche sans glisser sur la peau.")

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
        for n in ("cut_plane", "cut_line", "joint_plane", "support", "ergots", "ergots_conflit"):
            self.plotter.remove_actor(n)
        try:
            info = section_info(self.V, self.F, zc)
        except Exception:      # noqa: BLE001
            info = None
        self.info = info
        self.update_run_state()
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
        txt = (f"Section : {info['area']:.0f} mm², {info['nLoops']} contour(s) ; "
               f"plan de joint à {fr.angle:.2f}° ; fond du moule à z = {fr.zb:.1f}")
        # ergots (aperçu) : rouge si le plan de joint coupe leur poche
        try:
            for k in ("ergAngles", "ergW", "ergDepth", "ergH", "ergZ", "ergClear", "baseClear"):
                p[k] = self._get(k)
            polyM = fr.fwd(np.c_[info["poly"], np.full(len(info["poly"]), zc)])[:, :2]
            o = (-p["partOffset"], 0.0)
            bad = {a for a, _, _ in ergot_joint_check(polyM, p, o)}
            blocks = {False: [], True: []}
            for e in ergot_feet(polyM, p, 0, o):
                bot = fr.bwd(np.c_[e["foot"], np.full(4, e["z0"])])
                top = fr.bwd(np.c_[e["foot"], np.full(4, e["z0"] + e["hh"])])
                blk = pv.PolyData(np.vstack([bot, top]),
                                  faces=np.hstack([[4, 0, 1, 2, 3], [4, 4, 5, 6, 7], [4, 0, 1, 5, 4], [4, 1, 2, 6, 5],
                                                   [4, 2, 3, 7, 6], [4, 3, 0, 4, 7]]))
                blocks[e["angle"] in bad].append(blk)
            for conflict, name, col in ((False, "ergots", "#d9c3a5"), (True, "ergots_conflit", "#e74c3c")):
                if blocks[conflict]:
                    self.plotter.add_mesh(pv.merge(blocks[conflict]), name=name, color=col)
            if bad:
                txt += ("<br><span style='color:#c0392b'><b>Ergot(s) à " + ", ".join(f"{a:g}°" for a in sorted(bad))
                        + " coupé(s) par le plan de joint</b> (en rouge) : la poche serait partagée entre les deux "
                        "demi-moules, avec une lame très fine d'un côté. Changer l'angle de l'ergot.</span>")
        except Exception:      # noqa: BLE001  (angles d'ergots en cours de saisie)
            pass
        self.cut_info.setText(txt)
        self.refresh_layers()

    # ------------------------------------------------------------------ zones
    def schedule_thickness(self, *_):
        self._thick_timer.start()

    def recompute_thickness(self):
        if self.V is None:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.T, _ = Z.thickness_field(self.V, self.F, self.liner.value(), self.zones, G=self.G,
                                          log=lambda *a: None)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.refresh_skin()

    def refresh_skin(self, *_):
        """Peau : carte des épaisseurs de silicone (case « Carte des épaisseurs ») ou couleur unie.
        Arêtes vives (> 30°) séparées : une pièce à angles droits garde des faces nettes, sans traînées."""
        if self.V is None:
            return
        if self.T is None:
            self.T = np.full(len(self.V), self.liner.value())
        self.skin["epaisseur"] = self.T
        lo, hi = float(self.T.min()), float(self.T.max())
        if self.mode == "region" and self.cur_lab is not None:
            # choix de la région : chaque côté du contour dans sa couleur, le contour en sombre
            lab = self.cur_lab
            big = np.argsort(-np.bincount(lab[lab >= 0]))
            rank = np.full(lab.max() + 2, -1)
            rank[big] = np.arange(len(big))
            pal = np.array([[70, 140, 230], [80, 200, 120], [240, 170, 60], [200, 90, 200], [90, 200, 200]], np.uint8)
            col = np.where(lab[:, None] >= 0, pal[np.clip(rank[lab], 0, len(pal) - 1)], [[60, 60, 60]]).astype(np.uint8)
            self.skin["region"] = col
            self.plotter.remove_scalar_bar("Silicone (mm)") if "Silicone (mm)" in self.plotter.scalar_bars else None
            self.plotter.add_mesh(self.skin, name="peau", scalars="region", rgb=True, smooth_shading=True,
                                  split_sharp_edges=True,
                                  show_scalar_bar=False, specular=0.15)
        elif self.layer_boxes["carte"].isChecked():
            self.plotter.add_mesh(self.skin, name="peau", scalars="epaisseur", cmap="viridis", smooth_shading=True,
                                  split_sharp_edges=True,
                                  clim=[lo, max(lo + 0.5, hi)], specular=0.15,
                                  scalar_bar_args={"title": "Silicone (mm)", "fmt": "%.1f"})
        else:
            self.plotter.remove_scalar_bar("Silicone (mm)") if "Silicone (mm)" in self.plotter.scalar_bars else None
            self.plotter.add_mesh(self.skin, name="peau", color="#d9c3a5", smooth_shading=True, split_sharp_edges=True,
                                  show_scalar_bar=False, specular=0.15)
        self.picker.InitializePickList()
        self.picker.AddPickList(self.plotter.renderer.actors["peau"])
        self._draw_marks()
        self.refresh_layers()

    def _outline(self, path):
        idx = np.r_[path, path[0]]
        P = self.V[idx] + 0.3 * self.vn[idx]      # légèrement décollé de la peau, toujours visible
        return np.repeat(P, 2, axis=0)[1:-1]

    def _draw_marks(self):
        for n in [a for a in list(self.plotter.renderer.actors) if a in ("pts", "trace", "tube")
                  or a.startswith("zone_")]:
            self.plotter.remove_actor(n)
        sel = self.zone_list.currentRow()
        for k, path in enumerate(self.zone_paths):
            on = k == sel
            self.plotter.add_lines(self._outline(path), color="#ff2d2d" if on else "#ffffff",
                                   width=6 if on else 3, name=f"zone_{k}")
        if self.cur_pts:
            self.plotter.add_points(np.array(self.cur_pts), name="pts", color="#ff2d2d", point_size=14,
                                    render_points_as_spheres=True)
        if self.cur_path is not None:
            self.plotter.add_lines(self._outline(self.cur_path), color="#ff8c00", width=5, name="trace")
        if self.tube is not None:
            self.plotter.add_mesh(pv.Sphere(radius=2.5, center=self.tube), name="tube", color="#8e44ad")
        self.plotter.render()

    def _set_mode(self, mode, hint=""):
        self.mode = mode
        self.zone_hint.setText(hint if mode in ("zone", "region") else "")
        self.plotter.interactor.setCursor(QtCore.Qt.CrossCursor if mode else QtCore.Qt.ArrowCursor)
        if hint:
            self.say(hint)

    def start_zone(self):
        if self.V is None:
            return
        self.zone_list.setCurrentRow(-1)
        self.cur_pts, self.cur_path, self.cur_lab = [], None, None
        self.btn_close.setEnabled(True)
        self._set_mode("zone", "Nouvelle zone : clic gauche (sans glisser) sur la peau pour poser les points "
                               "du contour, puis « Fermer le tracé ».")
        self._draw_marks()

    def undo_point(self):
        if self.mode == "region":
            self.cur_path, self.cur_lab = None, None
            self.btn_close.setEnabled(True)
            self._set_mode("zone", "Contour rouvert : ajouter ou retirer des points, puis « Fermer le tracé ».")
            self.refresh_skin()
            return
        elif self.cur_pts:
            self.cur_pts.pop()
        self._draw_marks()

    def close_zone(self):
        if len(self.cur_pts) < 3:
            self.say("Il faut au moins 3 points.")
            return
        idx = Z.nearest_vertices(self.V, self.cur_pts)
        try:
            ordre, _ = Z.order_points(self.G, idx)     # relie chaque point à ses plus proches, pas l'ordre des clics
            self.cur_pts = [self.cur_pts[k] for k in ordre]
            path = Z.closed_path(self.G, idx[ordre], ordre=False)
        except ValueError as e:
            self.say(str(e))
            return
        bar = np.zeros(len(self.V), bool)
        bar[path] = True
        lab, sizes, bar = Z.regions(self.G, bar)
        self.cur_path, self.cur_lab = path, lab
        self.btn_close.setEnabled(False)
        self._set_mode("region", "Contour fermé : les régions séparées par le contour sont colorées. "
                                 "Clic gauche dans la région à épaissir.")
        self.refresh_skin()

    def _zone_label(self, k, z):
        return f"Zone {k + 1} : {z['thick']:.1f} mm — {len(z['points'])} points"

    def _rebuild_zone_list(self, select=-1):
        self.zone_list.blockSignals(True)
        self.zone_list.clear()
        for k, z in enumerate(self.zones):
            self.zone_list.addItem(self._zone_label(k, z))
        self.zone_list.setCurrentRow(select)
        self.zone_list.blockSignals(False)
        self.zone_list.blockSignals(False)

    def _zone_selected(self, row):
        if 0 <= row < len(self.zones):
            self.zone_thick.blockSignals(True)
            self.zone_thick.setValue(self.zones[row]["thick"])
            self.zone_thick.blockSignals(False)
            self.say(f"Zone {row + 1} sélectionnée (contour rouge) : « Épaisseur de la zone » la modifie.")
        self._draw_marks()

    def _zone_thick_changed(self, v):
        row = self.zone_list.currentRow()
        if 0 <= row < len(self.zones):
            self.zones[row]["thick"] = float(v)
            self.zone_list.item(row).setText(self._zone_label(row, self.zones[row]))
            self.schedule_thickness()

    def delete_zone(self):
        r = self.zone_list.currentRow()
        if 0 <= r < len(self.zones):
            del self.zones[r]
            del self.zone_paths[r]
            self._rebuild_zone_list()
            self.recompute_thickness()

    def _paths_from_zones(self):
        self.zone_paths = []
        for z in self.zones:
            try:
                self.zone_paths.append(Z.closed_path(self.G, Z.nearest_vertices(self.V, z["points"])))
            except ValueError:
                self.zone_paths.append(np.zeros(0, int))

    # ------------------------------------------------------------------ injection
    def start_tube(self):
        if self.V is None:
            return
        self._set_mode("tube", "Injection : clic gauche (sans glisser) sur la peau à l'endroit du point d'injection.")

    def clear_tube(self):
        self.tube = None
        self.tube_info.setText("aucun")
        self.update_run_state()
        self._draw_marks()

    # ------------------------------------------------------------------ clic sur la peau
    def _on_press(self, *_):
        self._press = (self.plotter.iren.get_event_position(), time.time()) if self.mode else None

    def _on_release(self, *_):
        if not self._press or not self.mode or self.V is None:
            return
        (x0, y0), t0 = self._press
        x, y = self.plotter.iren.get_event_position()
        self._press = None
        if abs(x - x0) + abs(y - y0) > 5 or time.time() - t0 > 0.6:
            return                      # c'était une rotation de la vue
        if not self.picker.Pick(x, y, 0, self.plotter.renderer) or self.picker.GetCellId() < 0:
            self.say("Clic hors de la peau.")
            return
        self.on_pick(np.array(self.picker.GetPickPosition()))

    def on_pick(self, p):
        i = int(self.kd.query(p)[1])
        q = self.V[i].tolist()
        if self.mode == "zone":
            self.cur_pts.append(q)
            self.say(f"{len(self.cur_pts)} point(s). Continuer, puis « Fermer le tracé » (3 points minimum).")
        elif self.mode == "region":
            if self.cur_lab[i] < 0:
                self.say("Clic sur le contour lui-même : cliquer franchement d'un côté.")
                return
            z = {"points": self.cur_pts, "thick": self.zone_thick.value(), "falloff": 0, "select": [q]}
            self.zones.append(z)
            self.zone_paths.append(self.cur_path)
            self.cur_pts, self.cur_path, self.cur_lab = [], None, None
            self._set_mode(None)
            self._rebuild_zone_list(len(self.zones) - 1)
            self.say(f"Zone {len(self.zones)} ajoutée ({z['thick']:.1f} mm).")
            self.layer_boxes["carte"].blockSignals(True)
            self.layer_boxes["carte"].setChecked(True)
            self.layer_boxes["carte"].blockSignals(False)
            self.recompute_thickness()
            return
        elif self.mode == "tube":
            self.tube = q
            self.tube_info.setText("({:.1f}, {:.1f}, {:.1f})".format(*q))
            self._set_mode(None)
            self.update_run_state()
            self.say("Point d'injection placé.")
        self._draw_marks()

    # ------------------------------------------------------------------ couches
    def refresh_layers(self, *_):
        vis = {k: cb.isChecked() for k, cb in self.layer_boxes.items()}
        acts = self.plotter.renderer.actors
        for name, key in [("peau", "peau"), ("pts", "peau"), ("trace", "peau"), ("tube", "peau"),
                          ("cut_plane", "coupe"), ("cut_line", "coupe"), ("support", "coupe"), ("ergots", "coupe"),
                          ("ergots_conflit", "coupe"), ("joint_plane", "joint")]                 + [(a, "peau") for a in acts if str(a).startswith("zone_")] + [(k, k) for k, _, _ in PIECES]:
            if name in acts:
                acts[name].SetVisibility(vis.get(key, True))
        self.plotter.render()

    # ------------------------------------------------------------------ envoi vers une autre appli
    def _result_files(self, ext):
        d = Path(self.result_dir or "")
        return [d / f"{k}{ext}" for k, _, _ in PIECES if (d / f"{k}{ext}").exists()]

    def _open_send_menu(self):
        apps = liens.autres(".step")
        apps += [a for a in liens.autres(".stl") if a["id"] not in {x["id"] for x in apps}]
        if not apps:
            QtWidgets.QMessageBox.information(
                self, "Envoyer les pièces",
                "Aucune appli compatible n'est enregistrée sur cet ordinateur.\n\n"
                "Lancez une fois l'appli de destination (par exemple Atlas) : elle s'enregistre au démarrage "
                "et apparaîtra ensuite ici, où qu'elle soit installée.")
            return
        m = self._send_menu
        m.clear()
        for fiche in apps:
            for ext in (".step", ".stl"):
                if ext in [e.lower() for e in fiche.get("ouvre", [])]:
                    act = m.addAction(f"{fiche.get('nom', fiche['id'])} — pièces en {ext[1:].upper()}")
                    act.triggered.connect(lambda _=False, fi=fiche, e=ext: self._send_to(fi, e))
        m.exec(self.btn_send.mapToGlobal(QtCore.QPoint(0, self.btn_send.height())))

    def _send_to(self, fiche, ext):
        files = self._result_files(ext)
        if not files:
            self.say("Aucune pièce à envoyer dans ce format.")
            return
        try:
            liens.envoyer(fiche, files)
            self.say(f"{len(files)} pièce(s) envoyée(s) vers {fiche.get('nom', fiche['id'])}.")
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, "Envoi", f"Impossible de lancer {fiche.get('nom')} : {e}")

    # ------------------------------------------------------------------ projet
    def collect(self):
        params = {k: self._get(k) for _, _, it in GROUPS for k, _, _ in it}
        if not params.get("tubeSupportW"):
            params["tubeSupportW"] = None
        params.update(zCut=self.zcut.value(), liner=self.liner.value(),
                      partAngle=None if self.part_auto.isChecked() else self.part_angle.value(),
                      airZ=None if self.air_auto.isChecked() else self.air_z.value(),
                      airOn=1 if self._on("air") else 0)
        return dict(entree=self.path, axe=self.axis.currentText(), params=params, zones=self.zones,
                    parties={gid: self._on(gid) for gid in OPTIONS},
                    tubes=[self.tube] if self.tube is not None else [], pas=self.pas.value(),
                    faces_organiques=self.nfaces.value(), surfaces=self.surfaces.currentText(),
                    sortie=self.out_dir.text())

    def save_project(self):
        p, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Enregistrer le projet", str(chemins.dossier_resultats() / "projet.json"),
                                                     "Projet (*.json)")
        if p:
            Path(p).write_text(json.dumps(self.collect(), indent=2, ensure_ascii=False), encoding="utf-8")
            self.say(f"Projet enregistré : {p}")

    def load_project(self, p=None):
        if not p:
            p, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Ouvrir un projet", str(chemins.dossier_resultats()),
                                                         "Projet (*.json)")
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
            parties = dict(cfg.get("parties") or {})
            parties.setdefault("air", bool(prm.get("airOn", 0)))
            for gid, on in parties.items():
                if gid in self.sections:
                    self.sections[gid].set_enabled(on)
            self.air_auto.setChecked(prm.get("airZ") is None)
            if prm.get("airZ") is not None:
                self.air_z.setValue(prm["airZ"])
            self.zones = cfg.get("zones", [])
            self._paths_from_zones()
            self._rebuild_zone_list()
            t = cfg.get("tubes") or []
            self.tube = t[0] if t else None
            self.tube_info.setText("aucun" if self.tube is None else "({:.1f}, {:.1f}, {:.1f})".format(*self.tube))
            self.update_run_state()
            self.pas.setValue(cfg.get("pas", 0.5))
            self.nfaces.setValue(cfg.get("faces_organiques", 40000))
            self.surfaces.setCurrentText(cfg.get("surfaces", "nurbs"))
            if cfg.get("sortie"):
                self.out_dir.setText(cfg["sortie"])
            self.recompute_thickness()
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
        if self.proc is not None or not self.btn_run.isEnabled():
            return
        cfg = self.collect()
        # parties décochées : absentes du moule (les réglages restent enregistrés dans le projet)
        prm = cfg["params"]
        if not self._on("injection"):
            cfg["tubes"] = []
        if not self._on("vis"):
            prm.update(boltMode="nombre", boltN=0, pinOn=0)
        if not self._on("conges"):
            prm.update(filletIn=0, filletOut=0)
        out = Path(cfg["sortie"])
        out.mkdir(parents=True, exist_ok=True)
        cfg_path = out / "projet.json"
        cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        self.log.clear()
        self.progress.setValue(0)
        self.summary.setText("")
        self.proc = QtCore.QProcess(self)
        self.proc.setWorkingDirectory(chemins.dossier_travail())
        env = QtCore.QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")      # progression lue au fil de l'eau (exécutable : pas de -u)
        env.insert("MORPHEUS_GPU", "1" if self.use_gpu.isChecked() else "0")
        env.insert("MORPHEUS_REMAILLAGE", "1" if self.uniform.isChecked() else "0")
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read_proc)
        self.proc.finished.connect(self._proc_done)
        cmd = chemins.commande_calcul()
        if sys.platform == "win32" and chemins.FIGE:     # calcul (console) sans fenêtre noire
            try:
                def _sans_console(a):
                    a.flags |= 0x08000000                # CREATE_NO_WINDOW
                self.proc.setCreateProcessArgumentsModifier(_sans_console)
            except Exception:      # noqa: BLE001
                pass
        self.proc.start(cmd[0], cmd[1:] + ["moule", cfg["entree"], "-o", str(out), "--config", str(cfg_path)])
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
        self.btn_cancel.setEnabled(False)
        self.update_run_state()
        if not ok:
            self.say("Échec ou annulation : voir le journal.")
            return
        self.progress.setValue(100)
        self.btn_open_dir.setEnabled(True)
        self.btn_send.setEnabled(True)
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


def demarrer(app, fichiers=(), ecran=None):
    """Fenêtre principale (après l'écran de démarrage) ; ouvre un scan (STEP/STL) ou un projet (.json)."""
    from . import __version__
    app.setWindowIcon(make_icon())
    w = MainWindow()
    w.setWindowIcon(make_icon())
    if ecran is not None:
        ecran.avancer(0.85, "Préparation de la vue 3D…")
    w.showMaximized()          # agrandie à l'ouverture (barre de titre et barre des tâches conservées)
    if ecran is not None:
        app.processEvents()
        ecran.avancer(1.0, "Prêt")
        ecran.close()
        w.raise_()
        w.activateWindow()
    # fiche de liens : les autres applis compatibles peuvent nous envoyer des fichiers
    liens.enregistrer("Morpheus", __version__, chemins.commande_appli(), [".step", ".stp", ".stl", ".json"],
                      None if chemins.FIGE else chemins.ROOT)
    fichiers = [f for f in fichiers if Path(f).exists()]
    projets = [f for f in fichiers if Path(f).suffix.lower() == ".json"]
    scans = [f for f in fichiers if Path(f).suffix.lower() in (".step", ".stp", ".stl")]
    if projets:
        w.load_project(projets[0])
    elif scans:
        w.load(scans[0])
    code = app.exec()
    sys.stdout and sys.stdout.flush()
    os._exit(code)     # sortie directe : évite le nettoyage lent des bibliothèques natives


def main():
    from .demarrage import lancer
    lancer(sys.argv[1:])
if __name__ == "__main__":
    main()
