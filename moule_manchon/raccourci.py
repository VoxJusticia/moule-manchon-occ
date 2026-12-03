"""Raccourci « application de bureau » (Windows) : icône + raccourcis Bureau et menu Démarrer.

    python -m moule_manchon.raccourci

Crée `moule_manchon/icone_main.ico` (dessinée par le programme, plusieurs tailles), puis un raccourci
« Moule de manchon » sur le Bureau et dans le menu Démarrer. Le raccourci lance l'interface avec le
Python de l'environnement (.venv), sans fenêtre de console.
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

PKG = Path(__file__).resolve().parent
ROOT = PKG.parent
NOM = "Moule de manchon"


def write_ico(path, sizes=(16, 24, 32, 48, 64, 128, 256)):
    """Fichier .ico multi-tailles (images PNG intégrées, format accepté depuis Windows Vista)."""
    from .app import make_icon
    icon = make_icon()
    pngs = []
    for n in sizes:
        buf = QtCore.QBuffer()
        buf.open(QtCore.QIODevice.WriteOnly)
        icon.pixmap(n, n).toImage().save(buf, "PNG")
        pngs.append((n, bytes(buf.data())))
    head = struct.pack("<HHH", 0, 1, len(pngs))
    off = 6 + 16 * len(pngs)
    dirs, data = b"", b""
    for n, png in pngs:
        dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(png), off + len(data))
        data += png
    Path(path).write_bytes(head + dirs + data)


def _dossier(nom):
    """Dossier spécial Windows (Bureau éventuellement redirigé vers OneDrive, menu Démarrer)."""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", f"[Environment]::GetFolderPath('{nom}')"],
                         capture_output=True, text=True, check=True)
    return Path(out.stdout.strip())


def creer_raccourci(lnk, cible, args, dossier, icone):
    ps = ("$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK); "
          "$s.TargetPath = $env:CIBLE; $s.Arguments = $env:ARGS; $s.WorkingDirectory = $env:DOSSIER; "
          "$s.IconLocation = $env:ICONE + ',0'; $s.Description = $env:NOM; $s.Save()")
    env = dict(os.environ, LNK=str(lnk), CIBLE=str(cible), ARGS=args, DOSSIER=str(dossier), ICONE=str(icone),
               NOM=NOM)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True)


def main():
    if sys.platform != "win32":
        sys.exit("Raccourcis : Windows seulement.")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)   # noqa: F841
    ico = PKG / "icone_main.ico"   # nom changé avec l'icône : Windows garde en cache l'image par chemin
    (PKG / "icone.ico").unlink(missing_ok=True)
    write_ico(ico)
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe") if exe.with_name("pythonw.exe").exists() else exe
    faits = []
    for nom in ("Desktop", "Programs"):
        lnk = _dossier(nom) / f"{NOM}.lnk"
        creer_raccourci(lnk, pyw, "-m moule_manchon.app", ROOT, ico)
        faits.append(lnk)
    print("Icône :", ico)
    for f in faits:
        print("Raccourci :", f)


if __name__ == "__main__":
    main()
