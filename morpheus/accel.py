"""Accélération des calculs lourds : carte graphique NVIDIA si disponible, sinon tous les cœurs du CPU.

Le GPU est facultatif : sans CuPy, sans carte NVIDIA ou avec un pilote trop ancien, tout passe
automatiquement par le CPU (mêmes calculs, mêmes résultats). Variable d'environnement :
    MORPHEUS_GPU=0   force le CPU     (défaut : GPU si disponible)

Installation du GPU (facultative, carte NVIDIA) :
    .venv\\Scripts\\python -m pip install "cupy-cuda13x[ctk]"
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor

import numpy as np

_STATE = {}


def _cuda_embarque():
    """Exécutable : CUDA (runtime, compilateur de noyaux, en-têtes) est livré dans _internal/nvidia."""
    import sys
    from pathlib import Path
    if not getattr(sys, "frozen", False):
        return
    base = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    cu = base / "nvidia" / "cu13"
    if not cu.exists():
        return
    os.environ.setdefault("CUDA_PATH", str(cu))
    for d in (cu / "bin" / "x86_64", cu / "bin", cu / "lib"):
        if d.exists():
            if hasattr(os, "add_dll_directory"):
                os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ.get("PATH", "")


def gpu():
    """Module CuPy si un GPU NVIDIA utilisable est présent (testé une fois), sinon None."""
    if "cp" in _STATE:
        return _STATE["cp"]
    cp = None
    if os.environ.get("MORPHEUS_GPU", "1").strip() not in ("0", "non", "false", "False"):
        try:
            _cuda_embarque()
            import cupy
            if cupy.cuda.runtime.getDeviceCount() > 0:
                k = _kernel(cupy)                                    # compile et exécute un essai
                q = cupy.zeros((1, 3)); v = cupy.asarray([[1.0, 0, 0], [1, 1, 0], [1, 0, 1]])
                out = cupy.empty(1)
                k((1,), (1,), (q, v, cupy.asarray([[0, 1, 2]], cupy.int64), cupy.zeros((1, 1), cupy.int64),
                               cupy.asarray([0, 1, 1, 1], cupy.int64), cupy.zeros(1, cupy.int64),
                               np.int64(1), np.int64(1), out))
                if abs(float(out[0]) - 1.0) < 1e-12:
                    cp = cupy
        except Exception as e:      # noqa: BLE001  (pas de CuPy, pas de pilote, carte non prise en charge…)
            _STATE["raison"] = (f"{type(e).__name__}: {e}".splitlines() or ["?"])[0][:200]
            if os.environ.get("MORPHEUS_DEBUG"):
                import traceback
                _STATE["raison"] += "\n" + traceback.format_exc()
            cp = None
    _STATE["cp"] = cp
    return cp


def describe():
    cp = gpu()
    if cp is None:
        why = _STATE.get("raison")
        return f"CPU ({os.cpu_count()} cœurs)" + (f" — GPU indisponible : {why}" if why else "")
    name = cp.cuda.runtime.getDeviceProperties(0)["name"].decode()
    return f"GPU {name}"


# ------------------------------------------------------------------ distance point -> maillage
_SRC = r"""
extern "C" __global__
void pt_mesh_min(const double* Q, const double* V, const long long* F, const long long* vi,
                 const long long* start, const long long* tri_of, const long long nq, const long long k,
                 double* out)
{
    long long q = (long long)blockDim.x * blockIdx.x + threadIdx.x;
    if (q >= nq) return;
    const double px = Q[3*q], py = Q[3*q+1], pz = Q[3*q+2];
    double best = 1e300;
    for (long long kk = 0; kk < k; ++kk) {
        long long v = vi[q*k + kk];
        for (long long s = start[v]; s < start[v+1]; ++s) {
            long long t = tri_of[s];
            const double* a = V + 3*F[3*t]; const double* b = V + 3*F[3*t+1]; const double* c = V + 3*F[3*t+2];
            // Ericson, Real-Time Collision Detection (même formule que offset._pt_tri)
            double abx=b[0]-a[0], aby=b[1]-a[1], abz=b[2]-a[2];
            double acx=c[0]-a[0], acy=c[1]-a[1], acz=c[2]-a[2];
            double apx=px-a[0], apy=py-a[1], apz=pz-a[2];
            double d1=abx*apx+aby*apy+abz*apz, d2=acx*apx+acy*apy+acz*apz;
            double bpx=px-b[0], bpy=py-b[1], bpz=pz-b[2];
            double d3=abx*bpx+aby*bpy+abz*bpz, d4=acx*bpx+acy*bpy+acz*bpz;
            double cpx=px-c[0], cpy=py-c[1], cpz=pz-c[2];
            double d5=abx*cpx+aby*cpy+abz*cpz, d6=acx*cpx+acy*cpy+acz*cpz;
            double va=d3*d6-d5*d4, vb=d5*d2-d1*d6, vc=d1*d4-d3*d2;
            double rx, ry, rz;
            if (d1 <= 0 && d2 <= 0) { rx=a[0]; ry=a[1]; rz=a[2]; }
            else if (d3 >= 0 && d4 <= d3) { rx=b[0]; ry=b[1]; rz=b[2]; }
            else if (d6 >= 0 && d5 <= d6) { rx=c[0]; ry=c[1]; rz=c[2]; }
            else if (vc <= 0 && d1 >= 0 && d3 <= 0) {
                double den=d1-d3; if (fabs(den) < 1e-30) den = 1e-30; double w=d1/den;
                rx=a[0]+abx*w; ry=a[1]+aby*w; rz=a[2]+abz*w; }
            else if (vb <= 0 && d2 >= 0 && d6 <= 0) {
                double den=d2-d6; if (fabs(den) < 1e-30) den = 1e-30; double w=d2/den;
                rx=a[0]+acx*w; ry=a[1]+acy*w; rz=a[2]+acz*w; }
            else if (va <= 0 && (d4-d3) >= 0 && (d5-d6) >= 0) {
                double den=(d4-d3)+(d5-d6); if (fabs(den) < 1e-30) den = 1e-30; double w=(d4-d3)/den;
                rx=b[0]+(c[0]-b[0])*w; ry=b[1]+(c[1]-b[1])*w; rz=b[2]+(c[2]-b[2])*w; }
            else {
                double den=va+vb+vc; if (fabs(den) < 1e-30) den = 1e-30;
                double v_=vb/den, w=vc/den;
                rx=a[0]+abx*v_+acx*w; ry=a[1]+aby*v_+acy*w; rz=a[2]+abz*v_+acz*w; }
            double dx=px-rx, dy=py-ry, dz=pz-rz;
            double d = sqrt(dx*dx+dy*dy+dz*dz);
            if (d < best) best = d;
        }
    }
    out[q] = best;
}
"""


def _kernel(cp):
    if "k" not in _STATE:
        _STATE["k"] = cp.RawKernel(_SRC, "pt_mesh_min")
    return _STATE["k"]


def pt_mesh_min(Q, V, F, vi, start, tri_of, loop_cpu):
    """Distance minimale de chaque point Q aux triangles incidents à ses k sommets voisins vi.
    loop_cpu(Q, vi) : version NumPy (un cœur), découpée ici sur tous les cœurs sans GPU."""
    cp = gpu()
    if cp is not None:
        try:
            return _pt_mesh_gpu(cp, Q, V, F, vi, start, tri_of)
        except Exception:      # noqa: BLE001  (mémoire GPU insuffisante…) : repli CPU
            pass
    n = len(Q)
    nw = min(os.cpu_count() or 1, max(1, n // 20000))
    if nw <= 1:
        return loop_cpu(Q, vi)
    cuts = np.linspace(0, n, nw + 1).astype(int)
    with ThreadPoolExecutor(nw) as ex:
        parts = list(ex.map(lambda ab: loop_cpu(Q[ab[0]:ab[1]], vi[ab[0]:ab[1]]), zip(cuts[:-1], cuts[1:])))
    return np.concatenate(parts)


def _pt_mesh_gpu(cp, Q, V, F, vi, start, tri_of):
    k = _kernel(cp)
    gV = cp.asarray(np.ascontiguousarray(V, np.float64))
    gF = cp.asarray(np.ascontiguousarray(F, np.int64))
    gS = cp.asarray(np.ascontiguousarray(start, np.int64))
    gT = cp.asarray(np.ascontiguousarray(tri_of, np.int64))
    out = np.empty(len(Q))
    kk = vi.shape[1]
    CH = 4_000_000
    for s in range(0, len(Q), CH):
        q = cp.asarray(np.ascontiguousarray(Q[s:s + CH], np.float64))
        v = cp.asarray(np.ascontiguousarray(vi[s:s + CH], np.int64))
        o = cp.empty(len(q))
        n = len(q)
        k(((n + 255) // 256,), (256,), (q, gV, gF, v, gS, gT, np.int64(n), np.int64(kk), o))
        out[s:s + n] = cp.asnumpy(o)
    return out


# ------------------------------------------------------------------ distance euclidienne (EDT)
def edt(mask):
    """Distance euclidienne exacte (en voxels) de chaque voxel non nul au plus proche voxel nul."""
    cp = gpu()
    if cp is not None:
        try:
            from cupyx.scipy import ndimage as gnd
            r = gnd.distance_transform_edt(cp.asarray(mask))
            out = cp.asnumpy(r)
            del r
            cp.get_default_memory_pool().free_all_blocks()
            return out
        except Exception:      # noqa: BLE001
            pass
    from scipy import ndimage
    return ndimage.distance_transform_edt(mask)


# ------------------------------------------------------------------ plus proches voisins (CPU)
def kdtree(P):
    """Arbre de recherche des plus proches voisins. L'arbre « équilibré » par défaut de SciPy est
    ~9× plus lent en requêtes sur des points répartis sur une surface fine (scan, maillages) ;
    la variante non équilibrée (plan médian glissant) donne les mêmes voisins, bien plus vite."""
    from scipy.spatial import cKDTree
    return cKDTree(P, balanced_tree=False, compact_nodes=False)
