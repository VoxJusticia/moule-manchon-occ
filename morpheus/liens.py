"""Liens entre applications : s'envoyer des fichiers (STEP, STL…) d'une appli à l'autre.

Convention simple, sans serveur : chaque appli compatible dépose à chaque démarrage une petite fiche
JSON dans un dossier partagé de l'utilisateur :

    Windows : %APPDATA%\\LiensApplis\\<id>.json
    macOS   : ~/Library/Application Support/LiensApplis/<id>.json
    Linux   : ~/.config/LiensApplis/<id>.json   ($XDG_CONFIG_HOME s'il est défini)

    {"id": "morpheus", "nom": "Morpheus", "version": "1.3",
     "commande": ["C:\\\\...\\\\Morpheus.exe"],
     "dossier": "C:\\\\...",          (facultatif : dossier de travail pour lancer la commande)
     "ouvre": [".step", ".stp", ".stl"]}

Pour envoyer des fichiers à une autre appli : lire sa fiche, lancer `commande + [fichier1, fichier2…]`.
L'appli qui reçoit ouvre les fichiers passés en arguments. Une fiche dont la commande n'existe plus
(appli désinstallée ou déplacée) est ignorée. Voir docs/LIENS_APPLIS.md.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ID = "morpheus"


def dossier():
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "LiensApplis"


def enregistrer(nom, version, commande, ouvre, dossier_travail=None):
    """Dépose (ou met à jour) la fiche de cette appli. Sans effet en cas d'erreur."""
    try:
        d = dossier()
        d.mkdir(parents=True, exist_ok=True)
        fiche = dict(id=ID, nom=nom, version=version, commande=list(commande),
                     ouvre=[e.lower() for e in ouvre], maj=int(time.time()))
        if dossier_travail:
            fiche["dossier"] = str(dossier_travail)
        tmp = d / f"{ID}.json.tmp"
        tmp.write_text(json.dumps(fiche, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / f"{ID}.json")
    except OSError:
        pass


def autres(extension=None):
    """Applis compatibles installées (hors celle-ci), qui savent ouvrir `extension` si elle est donnée."""
    out = []
    try:
        fichiers = sorted(dossier().glob("*.json"))
    except OSError:
        return out
    for f in fichiers:
        try:
            fiche = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        cmd = fiche.get("commande") or []
        if fiche.get("id") == ID or not cmd or not Path(cmd[0]).exists():
            continue
        if extension and extension.lower() not in [e.lower() for e in fiche.get("ouvre", [])]:
            continue
        out.append(fiche)
    return out


def envoyer(fiche, fichiers):
    """Ouvre les fichiers dans l'autre appli (processus indépendant de celui-ci)."""
    cmd = list(fiche["commande"]) + [str(Path(f).resolve()) for f in fichiers]
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if sys.platform == "win32":
        kw["creationflags"] = 0x00000008 | 0x00000200    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
    cwd = Path(fiche.get("dossier") or Path(cmd[0]).parent)
    subprocess.Popen(cmd, cwd=str(cwd) if cwd.exists() else None, **kw)
