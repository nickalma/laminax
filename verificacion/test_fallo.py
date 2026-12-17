"""
T10 — Factor de seguridad de la pieza.
El percentil anterior subía de 2.25 a 5.00 añadiendo volumen sin carga y escondía concentradores
reales. Sin FEM: propiedades del criterio sobre campos conocidos. Con FEM: solución analítica y
estabilidad con la malla sobre el gancho.
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

MOTOR = os.path.dirname(os.path.abspath(__file__)) + "/.."
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402
from fallo import fos_de_pieza
from test_material import _gcode_bloque


def _nube(n=40, lado=20.0):
    x = (np.arange(n) + 0.5) * lado / n
    C = np.stack(np.meshgrid(x, x, x, indexing="ij"), -1).reshape(-1, 3)
    return C, np.full(len(C), (lado / n) ** 3)


def test_criterio():
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    C, V = _nube()
    no = np.zeros(len(C), bool)
    r = 1.0
    comprobar(abs(fos_de_pieza(np.full(len(C), 3.0), V, C, r, no)["fos"] - 3.0) < 1e-9, "campo uniforme: FoS exacto")

    # Concentrador real de 3 mm de radio, mayor que el radio crítico: no se puede esconder
    fos = np.full(len(C), 10.0)
    fos[np.linalg.norm(C - 10.0, axis=1) < 3.0] = 1.5
    base = fos_de_pieza(fos, V, C, r, no)["fos"]
    comprobar(abs(base - 1.5) < 1e-6, f"el concentrador real manda: FoS {base:.3f}")

    # Invariancia al tamaño: añadir volumen sin carga, lejos
    for k in (1, 3, 9):
        C2 = np.vstack([C + [100.0 * (i + 1), 0, 0] for i in range(k)] + [C])
        f2 = np.r_[np.full(k * len(C), 15.0), fos]
        V2 = np.r_[np.tile(V, k), V]
        fk = fos_de_pieza(f2, V2, C2, r, np.zeros(len(C2), bool))["fos"]
        comprobar(abs(fk - base) < 1e-9, f"+{k}x de volumen sin carga: FoS {fk:.3f} (igual)")

    # Pico de un solo elemento: el promedio lo atenúa, y se informa como pico
    fos = np.full(len(C), 10.0)
    i0 = np.argmin(np.linalg.norm(C - 10.0, axis=1))
    fos[i0] = 0.2
    res = fos_de_pieza(fos, V, C, r, no)
    comprobar(res["fos"] > 1.5 and abs(res["fos_pico"] - 0.2) < 1e-9,
              f"pico de un elemento: FoS {res['fos']:.2f}, pico informado {res['fos_pico']:.2f}")

    # Zona de apoyos: no manda, pero se informa
    fos = np.full(len(C), 10.0)
    zona = C[:, 0] < 3.0
    fos[C[:, 0] < 1.0] = 0.5
    res = fos_de_pieza(fos, V, C, r, zona)
    comprobar(res["fos"] > 5.0 and res["fos_apoyo"] < 1.0,
              f"apoyo apartado: FoS {res['fos']:.2f}, zona de apoyos {res['fos_apoyo']:.2f}")
    return ok


def _stl_caja(ruta, a, b, c):
    v = np.array([[0, 0, 0], [a, 0, 0], [a, b, 0], [0, b, 0], [0, 0, c], [a, 0, c], [a, b, c], [0, b, c]], float)
    t = [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
         [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]]
    with open(ruta, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(t)))
        for q in t:
            n = np.cross(v[q[1]] - v[q[0]], v[q[2]] - v[q[0]])
            n = n / np.linalg.norm(n)
            f.write(struct.pack("<12fH", *n, *v[q].ravel(), 0))


def _corre(cfg_dict, tmp, mat):
    c = cfg_dict
    for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
        c["archivos"][k] = os.path.join(tmp, n)
    ruta = os.path.join(tmp, "c.json")
    with open(ruta, "w") as f:
        json.dump(c, f)
    for cmd in (["prepara_pieza.py", "--config", ruta], ["resuelve.py", "--config", ruta, "--mat", mat]):
        r = subprocess.run([sys.executable] + cmd, cwd=MOTOR, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or r.stdout)[-800:])
    with open(c["archivos"]["output_report"]) as f:
        return json.load(f)["resultados"]


def test_barra(comprobar, mat_ruta, ZT):
    """Solución analítica: barra maciza a tracción en Z. En el centro el estado es uniaxial, σ = F/A
    y FoS = Z_T/σ (también caza una escala mal detectada, que cambia el área). Junto al empotramiento
    se impide la contracción lateral y el FoS baja: el de la pieza debe ser algo menor, nunca mayor."""
    import pyvista as pv
    with tempfile.TemporaryDirectory(dir=rutas.TRABAJO) as tmp:
        a, h, F = 10.0, 60.0, 1000.0
        stl, gc = os.path.join(tmp, "b.stl"), os.path.join(tmp, "b.gcode")
        _stl_caja(stl, a, a, h)
        _gcode_bloque(gc, a, a, h, 1.0)
        cfg = {"archivos": {"input_gcode": gc, "input_stl": stl},
               "malla": {"orden_elemento": 2, "objetivo_malla_mm": 2.0, "rotacion_z_deg": 0},
               "condiciones_contorno": {
                   "anclajes": [{"nombre": "base", "tipo": "end", "cara": "Z_min"}],
                   "fuerzas": [{"nombre": "tiro", "tipo": "end", "cara": "Z_max", "vector_N": [0, 0, F]}]}}
        r = _corre(cfg, tmp, mat_ruta)
        m = pv.read(os.path.join(tmp, "resultados.vtu"))
        z = m.cell_centers().points[:, 2]
        centro = float(np.median(np.asarray(m.cell_data["Factor_Seguridad"])[(z > 25) & (z < 35)]))
    esperado = ZT * a * a / F
    comprobar(abs(centro / esperado - 1) < 0.02, f"barra, centro: FoS {centro:.3f}, analítico {esperado:.3f} (±2 %)")
    comprobar(0.8 * esperado < r["factor_seguridad_minimo"] <= 1.01 * esperado,
              f"barra, pieza: FoS {r['factor_seguridad_minimo']:.3f}, no mayor que el analítico")


def test_fem():
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    mat_ruta = "MATERIALES/pla.json"
    mat = json.load(open(os.path.join(MOTOR, mat_ruta)))
    ZT = mat["resistencias_rotura_MPa"]["Z_T"]

    test_barra(comprobar, mat_ruta, ZT)

    # El relleno importa: misma viga en voladizo, misma carga, menos relleno => menos FoS.
    # Y el FoS no depende de la malla (±5 % entre las dos más finas).
    L, B, H, F = 60.0, 12.0, 8.0, 60.0

    def viga(rho, **malla):
        with tempfile.TemporaryDirectory(dir=rutas.TRABAJO) as tmp:
            stl, gc = os.path.join(tmp, "v.stl"), os.path.join(tmp, "v.gcode")
            _stl_caja(stl, L, B, H)
            _gcode_bloque(gc, L, B, H, rho)
            cfg = {"archivos": {"input_gcode": gc, "input_stl": stl},
                   "malla": {"orden_elemento": 2, "rotacion_z_deg": 0, **malla},
                   "condiciones_contorno": {
                       "anclajes": [{"nombre": "pared", "tipo": "end", "cara": "X_min"}],
                       "fuerzas": [{"nombre": "punta", "tipo": "end", "cara": "X_max", "vector_N": [0, 0, -F]}]}}
            return _corre(cfg, tmp, mat_ruta)["factor_seguridad_minimo"]

    fos = {f"{int(100 * r)} %": viga(r) for r in (1.0, 0.4, 0.2, 0.1)}
    v = list(fos.values())
    comprobar(v[0] > v[1] > v[2] > v[3],
              "FoS baja con el relleno: " + ", ".join(f"{k} {x:.2f}" for k, x in fos.items()))
    for rho in (1.0, 0.2):
        v = [viga(rho, objetivo_malla_mm=h) for h in (2.5, 1.6, 1.2)]
        comprobar(max(v[1:]) / min(v[1:]) - 1 < 0.05,
                  f"relleno {int(100 * rho)} %: FoS con la malla (2.5/1.6/1.2 mm) {np.round(v, 3).tolist()} "
                  f"(±5 % en las finas)")
    return ok


def test():
    print("=" * 70 + "\nT10  Factor de seguridad de la pieza\n" + "=" * 70)
    a = test_criterio()
    b = test_fem() if "--rapido" not in sys.argv else True
    return a and b


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
