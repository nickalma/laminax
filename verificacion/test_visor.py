"""
T14 — Formato del visor de la interfaz (exportar_web.py)
========================================================
Lo que se ve en la interfaz sale de este fichero, así que se comprueba contra una geometría conocida:
un cubo de 2×3×4 mm partido en tetraedros.

  · La piel tiene el área del cubo (52 mm²) y sus normales apuntan hacia fuera (volumen +24 mm³).
  · Los vecinos son simétricos y cada cara interior tiene exactamente uno.
  · Los campos vuelven intactos al leer el fichero.
"""
import os
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from exportar_web import calidad_tets, escribir, leer  # noqa: E402


def _cubo(n=3, L=(2.0, 3.0, 4.0)):
    """Rejilla n³ de cubos, cada uno en 6 tetraedros (Kuhn), con orientaciones mezcladas."""
    ejes = [np.linspace(0, l, n + 1) for l in L]
    X, Y, Z = np.meshgrid(*ejes, indexing="ij")
    puntos = np.stack([X.ravel(), Y.ravel(), Z.ravel()], axis=1)
    idx = lambda i, j, k: (i * (n + 1) + j) * (n + 1) + k
    kuhn = [(0, 1, 3, 7), (0, 1, 5, 7), (0, 2, 3, 7), (0, 2, 6, 7), (0, 4, 5, 7), (0, 4, 6, 7)]
    tets = []
    for i in range(n):
        for j in range(n):
            for k in range(n):
                v = [idx(i + a, j + b, k + c) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
                tets += [[v[p] for p in t] for t in kuhn]
    return puntos, np.array(tets)


def test():
    print("=" * 70 + "\nT14 Formato del visor de la interfaz\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    P, T = _cubo()
    campo = np.arange(len(T), dtype=float)
    u = P * 0.01
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, "v.bin")
        escribir(ruta, P, T, [{"id": "c", "nombre": "c", "grupo": "g", "unidad": "", "donde": "celda", "datos": campo},
                              {"id": "u", "nombre": "u", "grupo": "g", "unidad": "mm", "donde": "punto", "datos": u}])
        cab, a = leer(ruta)
    F = a["caras"].reshape(-1, 3).astype(int)
    X = a["puntos"].reshape(-1, 3).astype(float)
    area = 0.5 * np.linalg.norm(np.cross(X[F[:, 1]] - X[F[:, 0]], X[F[:, 2]] - X[F[:, 0]]), axis=1).sum()
    vol = np.einsum("ij,ij->i", X[F[:, 0]], np.cross(X[F[:, 1]], X[F[:, 2]])).sum() / 6
    comprobar(abs(area - 52) < 1e-4, f"área de la piel {area:.4f} mm² (esperado 52)")
    comprobar(abs(vol - 24) < 1e-4, f"normales hacia fuera: volumen {vol:.4f} mm³ (esperado +24)")
    V = a["vecinos"].astype(np.int64).reshape(-1, 4)
    piel = V == 0xFFFFFFFF
    comprobar(piel.sum() == len(F), f"caras de piel: {piel.sum()} vecinos vacíos y {len(F)} caras")
    sim = all(t in V[V[t0, i]] for t0, i in zip(*np.nonzero(~piel)) for t in [t0])
    comprobar(sim, "vecinos simétricos")
    comprobar(np.allclose(a["campo:c"], campo) and np.allclose(a["campo:u"].reshape(-1, 3), u, atol=1e-7),
              "los campos vuelven intactos")
    q = calidad_tets(P, T)
    comprobar(0 < q.min() <= q.max() <= 1 + 1e-9, f"calidad entre 0 y 1 ({q.min():.2f}–{q.max():.2f})")
    print(f"\n   {'✅ PASA' if ok else '❌ FALLA'}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
