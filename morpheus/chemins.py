"""Emplacements et commandes de l'appli (lancée depuis les sources Python).

Résultats dans <projet>/sortie, cache dans <projet>/.cache.
"""
from __future__ import annotations

import sys
from pathlib import Path

PKG = Path(__file__).resolve().parent
ROOT = PKG.parent                                    # racine du projet


def dossier_resultats():
    """Dossier par défaut des moules générés."""
    return ROOT / "sortie"


def dossier_cache():
    """Cache de lecture des STEP (maillage déjà converti)."""
    return ROOT / ".cache"


def commande_calcul():
    """Commande qui lance le calcul en ligne de commande (sortie texte lisible par l'interface)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        exe = exe.parent / "python.exe"      # pythonw n'a pas de sortie : le journal serait vide
    return [str(exe), "-u", "-m", "morpheus"]


def commande_appli():
    """Commande qui ouvre l'interface (utilisée par les autres applis pour nous envoyer un fichier)."""
    exe = Path(sys.executable)
    if sys.platform == "win32" and (exe.parent / "pythonw.exe").exists():
        exe = exe.parent / "pythonw.exe"     # pas de fenêtre de console
    return [str(exe), "-m", "morpheus"]


def dossier_travail():
    return str(ROOT)
