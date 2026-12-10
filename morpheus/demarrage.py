"""Écran de démarrage : logo, nom, version et barre de chargement.

N'importe que PySide6 : il s'affiche en une fraction de seconde, puis suit le chargement réel des
bibliothèques lourdes (calcul, vue 3D, OpenCascade, carte graphique) et la création de la fenêtre.

    python -m morpheus            interface (avec cet écran)
    python -m morpheus scan.step  interface, scan ouvert au démarrage
"""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

LOGO = Path(__file__).resolve().parent / "icone_main.png"
BLEU = QColor("#2f7de0")

# étapes : (message, modules, poids ≈ durée relative mesurée)
ETAPES = [
    ("Calcul numérique…", ["numpy", "scipy.spatial", "scipy.ndimage", "skimage.measure", "shapely"], 0.14),
    ("Moteur 3D (VTK)…", ["vtk"], 0.12),
    ("Vue 3D…", ["pyvista", "pyvistaqt"], 0.16),
    ("OpenCascade (CAO)…", ["morpheus.occtools"], 0.14),
    ("Calcul du moule…", ["morpheus.moule", "morpheus.pipeline", "morpheus.zones"], 0.08),
    ("Interface…", ["morpheus.app"], 0.06),
]


class Ecran(QWidget):
    W, H = 620, 340

    def __init__(self, version=""):
        super().__init__(None, Qt.SplashScreen | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(self.W, self.H)
        self.version = version
        self.value = 0.0
        self.message = "Démarrage…"
        self.logo = QPixmap(str(LOGO)) if LOGO.exists() else QPixmap()
        scr = QApplication.primaryScreen().availableGeometry()
        self.move(scr.center().x() - self.W // 2, scr.center().y() - self.H // 2)

    def avancer(self, value, message=None):
        self.value = max(self.value, min(1.0, value))
        if message:
            self.message = message
        self.repaint()
        QApplication.processEvents()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        card = QPainterPath()
        card.addRoundedRect(r, 14, 14)
        p.fillPath(card, QColor("#141b2b"))
        p.setPen(QPen(QColor("#2b3a5c"), 1))
        p.drawPath(card)
        if not self.logo.isNull():
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.drawPixmap(QRectF(40, 40, 190, 190), self.logo, QRectF(self.logo.rect()))
        p.setPen(QColor("#eef3fb"))
        f = QFont("Segoe UI", 28)
        f.setWeight(QFont.DemiBold)
        p.setFont(f)
        p.drawText(QRectF(258, 66, 340, 56), Qt.AlignLeft | Qt.AlignVCenter, "Morpheus")
        p.setPen(QColor("#9fb3d4"))
        p.setFont(QFont("Segoe UI", 12))
        p.drawText(QRectF(260, 122, 340, 28), Qt.AlignLeft | Qt.AlignVCenter, "Liner silicone · moule en CAO")
        if self.version:
            p.setPen(QColor("#6f82a6"))
            p.setFont(QFont("Segoe UI", 9))
            p.drawText(QRectF(260, 150, 340, 22), Qt.AlignLeft | Qt.AlignVCenter, f"Version {self.version}")
        x0, y0, bw = 40.0, self.H - 46.0, self.W - 80.0
        p.setPen(QColor("#8ea0c2"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(QRectF(x0, y0 - 26, bw, 20), Qt.AlignLeft | Qt.AlignVCenter, self.message)
        p.drawText(QRectF(x0, y0 - 26, bw, 20), Qt.AlignRight | Qt.AlignVCenter, f"{int(100 * self.value)} %")
        track = QPainterPath()
        track.addRoundedRect(QRectF(x0, y0, bw, 5), 2.5, 2.5)
        p.fillPath(track, QColor("#26324d"))
        if self.value > 0:
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(x0, y0, max(5.0, bw * self.value), 5), 2.5, 2.5)
            g = QLinearGradient(x0, 0, x0 + bw, 0)
            g.setColorAt(0, QColor("#7fd0ff"))
            g.setColorAt(1, BLEU)
            p.fillPath(bar, g)
        p.end()


def lancer(fichiers=()):
    """Écran de démarrage, chargement des bibliothèques, puis fenêtre principale."""
    from . import __version__
    if sys.platform == "win32":      # icône propre dans la barre des tâches (sinon celle de Python)
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("morpheus.app")
        except Exception:      # noqa: BLE001
            pass
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Morpheus")
    ecran = Ecran(__version__)
    ecran.show()
    app.processEvents()
    try:
        return _charger(app, ecran, fichiers)
    except Exception:      # noqa: BLE001   jamais bloqué sur l'écran de démarrage : on montre l'erreur
        import traceback
        from PySide6.QtWidgets import QMessageBox
        txt = traceback.format_exc()
        try:
            from .chemins import dossier_cache
            journal = dossier_cache().parent / "erreur_demarrage.txt"
            journal.parent.mkdir(parents=True, exist_ok=True)
            journal.write_text(txt, encoding="utf-8")
        except OSError:
            journal = None
        ecran.close()
        box = QMessageBox(QMessageBox.Critical, "Morpheus", "Morpheus n'a pas pu démarrer.")
        box.setInformativeText(f"Détail enregistré dans : {journal}" if journal else "")
        box.setDetailedText(txt)
        box.exec()
        return 1


def _charger(app, ecran, fichiers):
    fait = 0.0
    for msg, mods, w in ETAPES:
        ecran.avancer(fait, msg)
        for m in mods:
            try:
                importlib.import_module(m)
            except ImportError:
                pass
        fait += w
    ecran.avancer(fait, "Ouverture de la fenêtre…")
    from .app import demarrer
    return demarrer(app, fichiers, ecran)
