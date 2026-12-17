"""
T12 — Apoyos y cargas elegidos sobre triángulos del STL (la interfaz).
Una selección debe cubrir su área real en cualquier malla, también con el STL reescalado, y dar el
mismo resultado que definir la misma cara con una caja cuando la caja la captura bien.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rutas  # noqa: E402
from regiones import area_triangulos, leer_stl_binario  # noqa: E402
from test_material import _gcode_bloque  # noqa: E402


def _corre(c):
    with tempfile.TemporaryDirectory(dir=rutas.TRABAJO) as tmp:
        for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
            c["archivos"][k] = os.path.join(tmp, n)
        ruta = os.path.join(tmp, "c.json")
        with open(ruta, "w") as f:
            json.dump(c, f)
        subprocess.run([sys.executable, "prepara_pieza.py", "--config", ruta], cwd=MOTOR, capture_output=True, check=True)
        r = subprocess.run([sys.executable, "resuelve.py", "--config", ruta, "--mat", "MATERIALES/pla.json"],
                           cwd=MOTOR, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(r.stdout[-800:])
        area = float(re.search(r"repartidos en ([0-9.]+) mm²", r.stdout).group(1))
        with open(c["archivos"]["output_report"]) as f:
            return area, json.load(f)


def _stl_caja_fina(ruta, a, b, c, paso=2.0, escala=1.0):
    """Caja [0,a]x[0,b]x[0,c] con cada cara partida en triángulos de ~paso mm, como un STL de CAD
    real: una selección son muchos triángulos y no coincide con las caras de la malla de volumen."""
    tris = []
    for eje in range(3):
        u, v = [k for k in range(3) if k != eje]
        L = (a, b, c)
        nu, nv = max(1, int(round(L[u] / paso))), max(1, int(round(L[v] / paso)))
        for lado in (0.0, L[eje]):
            for i in range(nu):
                for j in range(nv):
                    q = []
                    for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1)):
                        p = [0.0, 0.0, 0.0]
                        p[eje], p[u], p[v] = lado, L[u] * (i + di) / nu, L[v] * (j + dj) / nv
                        q.append(p)
                    q = np.array(q) * escala
                    t1, t2 = [q[0], q[1], q[2]], [q[0], q[2], q[3]]
                    n = np.zeros(3)
                    n[eje] = 1.0 if lado > 0 else -1.0
                    for t in (t1, t2):
                        if np.dot(np.cross(t[1] - t[0], t[2] - t[0]), n) < 0:
                            t = [t[0], t[2], t[1]]
                        tris.append((n, t))
    with open(ruta, "wb") as f:
        f.write(b"\0" * 80 + struct.pack("<I", len(tris)))
        for n, t in tris:
            f.write(struct.pack("<12fH", *n, *np.ravel(t), 0))


def test():
    print("=" * 70 + "\nT12  Regiones elegidas sobre el STL\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    Lx, Ly, Lz = 60.0, 10.0, 6.0
    tmp = os.path.join(rutas.TRABAJO, "_t12")
    os.makedirs(tmp, exist_ok=True)
    gc = os.path.join(tmp, "viga.gcode")
    _gcode_bloque(gc, Lx, Ly, Lz, 1.0)

    def seleccion(stl, k):
        tri, nrm = leer_stl_binario(stl)
        cen = tri.mean(axis=1) / k
        apoyo = np.where((np.abs(cen[:, 0]) < 1e-3) & (nrm[:, 0] < -0.9))[0]
        fuerza = np.where((np.abs(cen[:, 2] - Lz) < 1e-3) & (nrm[:, 2] > 0.9) & (cen[:, 0] > Lx - 10))[0]
        return tri, apoyo, fuerza

    def caso(stl, apoyo, fuerza, **malla):
        return {"archivos": {"input_stl": stl, "input_gcode": gc},
                "malla": {"orden_elemento": 2, "rotacion_z_deg": 0, **malla},
                "condiciones_contorno": {
                    "anclajes": [{"nombre": "A", "tipo": "region", "triangulos": apoyo.tolist(),
                                  "union": {"tipo": "ideal"}}],
                    "fuerzas": [{"nombre": "F", "tipo": "region", "triangulos": fuerza.tolist(),
                                 "vector_N": [0, 0, -50]}]}}

    stl = os.path.join(tmp, "viga.stl")
    _stl_caja_fina(stl, Lx, Ly, Lz)
    tri, apoyo, fuerza = seleccion(stl, 1.0)
    a_f = float(area_triangulos(tri[fuerza]).sum())
    comprobar(abs(a_f - 100.0) < 0.01 and len(fuerza) > 20,
              f"índices del STL: {len(fuerza)} triángulos, {a_f:.2f} mm² (esperado 100.00)")

    d, fos = {}, {}
    for nombre, malla in (("nivel 3", {}), ("malla fina", {"objetivo_malla_mm": 1.2})):
        area, rep = _corre(caso(stl, apoyo, fuerza, **malla))
        d[nombre] = rep["resultados"]["desplazamiento_total_max_mm"]
        fos[nombre] = rep["resultados"]["factor_seguridad_minimo"]
        comprobar(abs(area / a_f - 1) < 0.05, f"{nombre}: {area:.1f} mm² de {a_f:.1f} (±5 %)")
        comprobar(abs(rep["auditoria_uniones"][0]["area_mm2"] / (Ly * Lz) - 1) < 0.05,
                  f"{nombre}: apoyo de {rep['auditoria_uniones'][0]['area_mm2']:.1f} mm² (esperado {Ly * Lz:.0f})")
        comprobar(rep["verificacion_equilibrio"]["error_relativo_pct"] < 0.1, f"{nombre}: reacción = carga")
    comprobar(abs(d["nivel 3"] / d["malla fina"] - 1) < 0.04,
              f"flecha: {d['nivel 3']:.3f} y {d['malla fina']:.3f} mm (±4 %)")
    comprobar(abs(fos["nivel 3"] / fos["malla fina"] - 1) < 0.03,
              f"FoS: {fos['nivel 3']:.3f} y {fos['malla fina']:.3f} (±3 %)")

    # STL a otra escala (el slicer lo reescaló): la misma selección debe seguir encontrando su cara
    k = 0.5
    stl2 = os.path.join(tmp, "viga_mitad.stl")
    _stl_caja_fina(stl2, Lx, Ly, Lz, escala=k)
    tri2, apoyo2, fuerza2 = seleccion(stl2, k)
    area, rep = _corre(caso(stl2, apoyo2, fuerza2))
    esperado = float(area_triangulos(tri2[fuerza2]).sum()) / k ** 2
    comprobar(abs(area / esperado - 1) < 0.10, f"STL a escala ×{k}: {area:.1f} mm², esperado {esperado:.1f} (±10 %)")
    comprobar(abs(rep["resultados"]["desplazamiento_total_max_mm"] / d["nivel 3"] - 1) < 0.05,
              "misma flecha que con el STL a tamaño real (±5 %)")
    shutil.rmtree(tmp, ignore_errors=True)
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
