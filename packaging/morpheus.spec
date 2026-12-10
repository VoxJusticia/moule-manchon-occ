# Construction PyInstaller (dossier, pas fichier unique : démarrage rapide).
#   python packaging/construire.py         (prépare l'icône puis lance PyInstaller)
# Deux exécutables partagent les mêmes bibliothèques :
#   « Morpheus »   interface, sans console
#   « morpheus-cli »  ligne de commande (calcul lancé par l'interface, contrôle « verifier »)
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ICI = Path(SPECPATH)
RACINE = ICI.parent
PKG = RACINE / "morpheus"
MAC = sys.platform == "darwin"
WIN = sys.platform == "win32"

datas = [(str(PKG / "icone_main.png"), "morpheus")]
binaries = []
exclus = []
hidden = collect_submodules("morpheus") + ["pyvistaqt", "vtkmodules.all", "skimage.measure", "pyacvd"]

# Carte graphique NVIDIA (CuPy) : Windows et Linux ; macOS n'a pas CUDA.
if not MAC:
    try:
        import cupy  # noqa: F401
        hidden += collect_submodules("cupy") + collect_submodules("cupyx") + collect_submodules("cupy_backends")
        hidden += ["graphlib"]          # module standard importé dynamiquement par CuPy
        # cuda.pathfinder (recherche des DLL CUDA) : sous-dossiers sans __init__.py, que PyInstaller ne
        # sait pas empaqueter -> copié tel quel (fichiers .py) et retiré de l'archive
        import cuda.pathfinder as _pf
        datas.append((str(Path(_pf.__file__).parent), "cuda/pathfinder"))
        exclus.append("cuda")
        # métadonnées des paquets : c'est par elles que cuda.pathfinder retrouve les DLL
        for dist in ("cupy-cuda13x", "cuda-pathfinder", "cuda-toolkit", "nvidia-cuda-runtime",
                     "nvidia-cuda-nvrtc", "nvidia-cublas", "nvidia-nvjitlink"):
            try:
                datas += copy_metadata(dist)
            except Exception:      # noqa: BLE001
                pass
        datas += collect_data_files("cupy", include_py_files=False)      # en-têtes pour compiler les noyaux
        datas += collect_data_files("cupyx", include_py_files=False)
        # seulement les bibliothèques CUDA utilisées (compilateur de noyaux, BLAS), pas tout le kit (1,6 Go)
        import nvidia
        nv = Path(list(nvidia.__path__)[0])
        garder = ("cudart", "nvrtc", "cublas", "nvjitlink")
        for f in nv.rglob("*"):
            if f.is_file() and (f.suffix.lower() in (".dll", ".so") or ".so." in f.name):
                if any(f.name.lower().startswith(g) or f.name.lower().startswith("lib" + g) for g in garder):
                    binaries.append((str(f), str(Path("nvidia") / f.parent.relative_to(nv))))
        inc = nv / "cu13" / "include"
        if inc.exists():
            datas.append((str(inc), "nvidia/cu13/include"))
    except ImportError:
        print("CuPy absent : exécutable sans calcul sur carte graphique")

a = Analysis(
    [str(ICI / "entree.py")],
    pathex=[str(RACINE)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hidden,
    excludes=["tkinter", "IPython", "jupyter", "notebook", "pytest", "PyQt5", "PyQt6",
              "trame", "trame_vtk", "pandas"] + exclus,
    noarchive=False,
)
# CUDA : seules les bibliothèques utilisées (runtime, compilateur de noyaux, BLAS) ; les autres
# (FFT, solveurs, matrices creuses, aléatoire : ~800 Mo) ne servent pas au calcul du moule.
INUTILES = ("cufft", "curand", "cusolver", "cusparse", "nvblas", "cufftw")
a.binaries = [b for b in a.binaries if not os.path.basename(b[0]).lower().startswith(INUTILES)]
pyz = PYZ(a.pure)
ico = str(ICI / "icone.ico") if WIN else (str(ICI / "icone.icns") if MAC else None)

gui = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Morpheus", console=False,
          icon=ico, upx=False, contents_directory="_internal")
cli = EXE(pyz, a.scripts, [], exclude_binaries=True, name="morpheus-cli", console=True,
          icon=ico, upx=False, contents_directory="_internal")
coll = COLLECT(gui, cli, a.binaries, a.datas, upx=False, name="Morpheus")

if MAC:
    app = BUNDLE(coll, name="Morpheus.app", icon=ico, bundle_identifier="io.github.voxjusticia.morpheus",
                 info_plist={"NSHighResolutionCapable": True,
                             "CFBundleDocumentTypes": [{"CFBundleTypeName": "Modèle 3D", "CFBundleTypeRole": "Viewer",
                                                        "CFBundleTypeExtensions": ["step", "stp", "stl"]}]})
