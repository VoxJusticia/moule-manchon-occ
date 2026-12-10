"""Emplacements et commandes, selon que l'appli tourne depuis les sources (Python) ou depuis
l'exécutable installé (PyInstaller).

Sources : résultats dans <projet>/sortie, cache dans <projet>/.cache (comme avant).
Exécutable : le dossier d'installation n'est pas modifiable ; résultats dans Documents/Morpheus,
cache dans le dossier de cache de l'utilisateur.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

FIGE = bool(getattr(sys, "frozen", False))          # True dans l'exécutable
PKG = Path(__file__).resolve().parent
ROOT = PKG.parent                                    # sources : racine du projet
NOM = "Morpheus"
EXE_GUI = "Morpheus"                         # exécutables (sans extension)
EXE_CLI = "morpheus-cli"


def _documents():
    if sys.platform == "win32":
        try:
            from PySide6.QtCore import QStandardPaths
            d = QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation)
            if d:
                return Path(d)
        except Exception:      # noqa: BLE001
            pass
    return Path.home() / "Documents"


def dossier_resultats():
    """Dossier par défaut des moules générés."""
    return (_documents() / NOM) if FIGE else (ROOT / "sortie")


def dossier_cache():
    """Cache de lecture des STEP (maillage déjà converti)."""
    if not FIGE:
        return ROOT / ".cache"
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / NOM / "cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / NOM
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "morpheus"


def _exe(nom):
    d = Path(sys.executable).resolve().parent
    for c in (d / (nom + ".exe"), d / nom):
        if c.exists():
            return c
    return d / nom


def commande_calcul():
    """Commande qui lance le calcul en ligne de commande (sortie texte lisible par l'interface)."""
    if FIGE:
        return [str(_exe(EXE_CLI))]
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        exe = exe.parent / "python.exe"      # pythonw n'a pas de sortie : le journal serait vide
    return [str(exe), "-u", "-m", "morpheus"]


def commande_appli():
    """Commande qui ouvre l'interface (utilisée par les autres applis pour nous envoyer un fichier)."""
    if FIGE:
        if sys.platform == "darwin":          # Contents/MacOS/<exe> dans le paquet .app
            return [str(Path(sys.executable).resolve())]
        return [str(_exe(EXE_GUI))]
    exe = Path(sys.executable)
    if sys.platform == "win32" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"     # pas de fenêtre de console
    return [str(exe), "-m", "morpheus"]


def dossier_travail():
    return str(Path(sys.executable).resolve().parent if FIGE else ROOT)
