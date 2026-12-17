"""
T11 — Leyes de relleno calculadas (homogeneizar.py) frente a referencias independientes.
Sin FEM ni ensayos: solución exacta del laminado, teoría de vigas de los entramados y la ley de
cubic medida y publicada por filaSim (CNC Kitchen, homogeneización de trayectoria real).
"""
import json
import os
import sys

import numpy as np

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
from homogeneizar import _C_iso, homogeneizar
from relleno import RUTA_CELDAS, detectar_patron, factores, normalizar_patron


def test():
    print("=" * 70 + "\nT11  Leyes de relleno calculadas\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    # Solver: macizo exacto y laminado en capas, con solución cerrada
    C = _C_iso()
    Ce, _ = homogeneizar(np.ones((8, 8, 8)), (1, 1, 1))
    comprobar(np.abs(Ce - C).max() < 1e-6, "celda maciza: tensor exacto")
    capas = np.zeros((4, 4, 32))
    capas[:, :, :16] = 1.0
    Ce, _ = homogeneizar(capas, (1, 1, 1), contraste=0.1)
    # Capas en Z, deformación impedida en el plano: C33 es la media armónica de los C33 de cada capa
    armonica = 1.0 / (0.5 / C[0, 0] + 0.5 / (0.1 * C[0, 0]))
    comprobar(abs(Ce[2, 2] / armonica - 1) < 0.01, f"laminado: C33 {Ce[2, 2]:.4f}, exacto {armonica:.4f}")

    tabla = json.load(open(RUTA_CELDAS))["patrones"]

    def fila(p, rho):
        return min(tabla[p]["tabla"], key=lambda f: abs(f["rho"] - rho))

    # Entramados: teoría de vigas
    for rho in (0.1, 0.2):
        f = fila("grid", rho)
        comprobar(abs(f["E_z"] / rho - 1) < 0.03, f"grid {rho:.0%}: E_z {f['E_z']:.3f} (ρ)")
        comprobar(0.9 < f["E_xy"] / (rho / 2) < 1.25, f"grid {rho:.0%}: E_xy {f['E_xy']:.3f} (≈ρ/2, más cruces)")
        f = fila("triangles", rho)
        comprobar(abs(f["E_xy"] / (rho / 3) - 1) < 0.20, f"triángulos {rho:.0%}: E_xy {f['E_xy']:.3f} (ρ/3)")
        f = fila("honeycomb", rho)
        comprobar(0.7 < f["E_xy"] / (1.5 * rho**3) < 2.0, f"honeycomb {rho:.0%}: E_xy {f['E_xy']:.4f} (1.5ρ³, muros cortos)")

    # Cubic: ley medida publicada, en su banda calibrada (20-70 %)
    for rho in (0.2, 0.4, 0.7):
        f = fila("cubic", rho)
        ref = 0.6933 * rho**1.3401
        comprobar(abs(f["E_xy"] / ref - 1) < 0.15, f"cubic {rho:.0%}: E_xy {f['E_xy']:.3f}, medido {ref:.3f} (±15 %)")

    # Líneas alternas: el periodo en Z depende de la densidad (dos capas de altura h, líneas a w/ρ)
    from homogeneizar import H_CAPA, W_CORDON, celda
    for rho in (0.1, 0.4):
        _, L = celda("rectilinear", rho)
        comprobar(abs(L[2] - 2 * H_CAPA * rho / W_CORDON) < 1e-9, f"rectilinear {rho:.0%}: periodo en Z {L[2]:.2f} = 2·h·ρ/w")
    g10, g40 = fila("rectilinear", 0.1)["shear"], fila("rectilinear", 0.4)["shear"]
    comprobar(g10 < 0.002 < g40, f"rectilinear: cortante entre capas {g10:.4f} (10 %) y {g40:.4f} (40 %)")

    # Interpolación y patrón
    F = factores("grid", np.array([1.0]))
    comprobar(abs(F["E_xy"][0] - 1) < 1e-9 and abs(F["S_xy"][0] - 1) < 1e-9, "densidad 1 = macizo")
    r = np.linspace(0.05, 1, 30)
    for p in tabla:
        m = factores(p, r)
        comprobar(all(np.all(np.diff(m[k]) > -1e-9) for k in ("E_xy", "E_z", "G_z", "G_xy", "S_xy", "S_z")),
                  f"{p}: rigidez y resistencia crecen con la densidad")
    comprobar(normalizar_patron("Sparse-Cubic")[0] is None and normalizar_patron("crosshatch") == ("rectilinear", False),
              "nombres de patrón: desconocido -> None; crosshatch -> rectilinear aproximado")
    # Patrón declarado en la cabecera o el final del G-code, en los dialectos de cada slicer
    import tempfile
    # Cura (app): ajustes al final, en trozos de 80 caracteres con "\n" literal; el nombre queda partido
    cura = ('{"global_quality": "[general]\\nversion = 4\\nname = Standard\\n\\n[values]\\nlayer_height = 0.2\\n", '
            '"extruder_quality": ["[general]\\nversion = 4\\n\\n[values]\\ninfill_pattern = gyroid\\n'
            'infill_sparse_density = 20\\n"]}')
    cura = "".join(f";SETTING_3 {cura[i:i + 80]}\n" for i in range(0, len(cura), 80))
    casos = {"; sparse_infill_pattern = cubic\n; top_fill_pattern = monotonic\n": "cubic",   # Orca
             "; top_fill_pattern = monotonic\n; fill_pattern = gyroid\n": "gyroid",          # Prusa
             "; infill_pattern = grid\n": "grid",                                              # CuraEngine
             cura: "gyroid",
             "; top_fill_pattern = monotonic\n": None}
    with tempfile.TemporaryDirectory() as tmp:
        for i, (texto, esperado) in enumerate(casos.items()):
            g = os.path.join(tmp, f"{i}.gcode")
            with open(g, "w") as f:
                f.write("G90\nG1 X1 Y1 E0.1\n" * 50 + texto)
            comprobar(detectar_patron(g) == esperado, f"patrón leído del G-code: {detectar_patron(g)} (esperado {esperado})")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
