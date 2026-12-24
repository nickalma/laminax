"""
T15 — Pieles alternas como laminado de dos capas (material.capas_cordon, relleno.densidad_macizo)
================================================================================================
Una piel de slicer alterna los cordones capa a capa (+45°/-45° en Cura y Orca). El lector reparte el
material en celdas de ~1 mm, que abarcan varias capas: con una sola dirección por celda el doble
ángulo de +45 y -45 se anula y salía 0°, la piel entera a lo largo de X. Se comprueba que:

  · una pared (una sola dirección) da dos capas iguales a esa dirección;
  · una piel alterna a ±45° da +45 y -45, y una a 0/90° da 0 y 90 (el ángulo cuádruple las separa);
  · la rigidez media de un laminado ±45 no tiene el acoplamiento C16 de una capa suelta;
  · densidad_macizo devuelve la lectura de las zonas macizas y 1 cuando no hay datos.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from material import capas_cordon  # noqa: E402
from infill import densidad_macizo  # noqa: E402


def _momentos(angulos_deg, pesos=None):
    t = np.radians(np.asarray(angulos_deg, float))
    w = np.ones_like(t) if pesos is None else np.asarray(pesos, float)
    return (np.array([(w * np.sin(2 * t)).sum()]), np.array([(w * np.cos(2 * t)).sum()]),
            np.array([(w * np.sin(4 * t)).sum()]), np.array([(w * np.cos(4 * t)).sum()]),
            np.array([w.sum()]))


def _igual_mod180(a, b, tol=1e-6):
    d = (np.degrees(a) - b + 90) % 180 - 90
    return abs(float(np.ravel(d)[0])) < tol


def _par(angulos, esperado):
    a, b = capas_cordon(*_momentos(angulos))
    e1, e2 = esperado
    return ((_igual_mod180(a, e1) and _igual_mod180(b, e2)) or
            (_igual_mod180(a, e2) and _igual_mod180(b, e1)))


def _C16_medio(t1, t2):
    """C16 del laminado medio con un material ortótropo cualquiera (sin UFL)."""
    C11, C22, C12, C66 = 2900.0, 2600.0, 1200.0, 1000.0

    def c16(t):
        m, n = np.cos(t), np.sin(t)
        return m**3 * n * C11 - m * n**3 * C22 - m * n * (m**2 - n**2) * (C12 + 2 * C66)
    return 0.5 * (c16(t1) + c16(t2)), c16(t1)


def test():
    print("=" * 70 + "\nT15 Alternating skins as a two-ply laminate\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    comprobar(_par([30] * 8, (30, 30)), "wall at 30°: two plies at 30°")
    comprobar(_par([45, -45] * 4, (45, -45)), "alternating skin ±45°: plies at +45 and -45 (it used to give 0°)")
    comprobar(_par([0, 90] * 4, (0, 90)), "alternating skin 0/90°: plies at 0 and 90")
    comprobar(_par([10, 70] * 4, (10, 70)), "alternating skin 10/70°: plies at 10 and 70")
    # Una celda que coge 3 capas a +45 y 2 a -45 sigue siendo casi un ±45
    a, b = (float(v[0]) for v in capas_cordon(*_momentos([45, -45, 45, -45, 45])))
    comprobar(abs(abs(np.degrees(a - b)) - 90) < 25, f"3 layers at +45 and 2 at -45: plies "
              f"{abs(np.degrees(a - b)):.0f}° apart (close to 90)")
    c_lam, c_capa = _C16_medio(np.radians(45), np.radians(-45))
    comprobar(abs(c_lam) < 1e-9 and abs(c_capa) > 1.0,
              f"C16 of the ±45 laminate: {c_lam:.1e} (a single ply: {c_capa:.0f} MPa)")
    vacio = capas_cordon(*(np.zeros(1) for _ in range(5)))
    comprobar(np.allclose(vacio, 0.0), "cell with no bead: 0°, no NaN")

    rng = np.random.default_rng(1)
    n = 2000
    vw = np.where(rng.random(n) < 0.5, 0.93, 0.0)
    vs = np.zeros(n)
    vi = np.where(vw > 0, 0.0, 0.2)
    rho = densidad_macizo(vw, vs, vi)
    comprobar(abs(rho - 0.93) < 1e-9, f"solid density: {rho:.3f} (expected 0.930)")
    comprobar(densidad_macizo(np.zeros(10), np.zeros(10), np.full(10, 0.2)) == 1.0,
              "no solid zones: reference 1 (nothing is changed)")
    print(f"\n   {'✅ PASS' if ok else '❌ FAIL'}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
