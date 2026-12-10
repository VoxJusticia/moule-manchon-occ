"""Construit l'exécutable de la plateforme courante dans dist/.

    python packaging/construire.py

Prépare l'icône (.ico Windows, .icns macOS) à partir de morpheus/icone_main.png, puis lance
PyInstaller avec packaging/morpheus.spec. Résultat : dist/Morpheus/ (Windows, Linux) ou
dist/Morpheus.app (macOS).
"""
import struct
import subprocess
import sys
from pathlib import Path

ICI = Path(__file__).resolve().parent
RACINE = ICI.parent
PNG = RACINE / "morpheus" / "icone_main.png"


def _png(img, n):
    from PySide6 import QtCore
    buf = QtCore.QBuffer()
    buf.open(QtCore.QIODevice.WriteOnly)
    img.scaled(n, n, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation).save(buf, "PNG")
    return bytes(buf.data())


def icones():
    from PySide6 import QtGui
    img = QtGui.QImage(str(PNG))
    # .ico : images PNG intégrées (Windows Vista et suivants)
    pngs = [(n, _png(img, n)) for n in (16, 24, 32, 48, 64, 128, 256)]
    off = 6 + 16 * len(pngs)
    dirs, data = b"", b""
    for n, p in pngs:
        dirs += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(p), off + len(data))
        data += p
    (ICI / "icone.ico").write_bytes(struct.pack("<HHH", 0, 1, len(pngs)) + dirs + data)
    # .icns : blocs PNG (ic07 128, ic08 256, ic09 512)
    blocs = b""
    for typ, n in ((b"ic07", 128), (b"ic08", 256), (b"ic09", 512)):
        p = _png(img, n)
        blocs += typ + struct.pack(">I", len(p) + 8) + p
    (ICI / "icone.icns").write_bytes(b"icns" + struct.pack(">I", len(blocs) + 8) + blocs)


if __name__ == "__main__":
    from PySide6 import QtGui  # noqa: F401
    from PySide6.QtWidgets import QApplication
    _app = QApplication.instance() or QApplication([])
    icones()
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--distpath", str(RACINE / "dist"), "--workpath", str(RACINE / "build"), str(ICI / "morpheus.spec")]
    sys.exit(subprocess.call(cmd, cwd=RACINE))
