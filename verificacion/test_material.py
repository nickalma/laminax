"""
T8/T9 — Del G-code a la rigidez. Las pruebas T1-T7 parten de un material dado y nunca ejecutan
esta cadena: por eso una pieza maciza pudo salir un 65 % más blanda con todo en verde.

T8: sin FEM ni slicer. G-code sintético de un bloque, con la densidad conocida de antemano.
T9: la cadena completa sobre una viga sintética con relleno al 10-100 %. Unos minutos.
"""
import json
import os
import subprocess
import sys
import tempfile

import numpy as np

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
from constitutivo import calcular_Cij, escalar_rigidez, matriz_6x6
from relleno import factores
from gcode import read_gcode_path_dense
from material import mapa_material

W, H = 0.4, 0.2
A_FIL = 0.25 * np.pi * 1.75**2


def _gcode_bloque(ruta, lx, ly, lz, rho, tipo_relleno="FILL", paredes=2):
    """Bloque [0,lx]x[0,ly]x[0,lz]: paredes concéntricas y relleno en líneas alternas a densidad rho."""
    e = [0.0]
    lin = ["M82", "G90", "G92 E0"]

    def tramo(x0, y0, x1, y1):
        e[0] += W * H * np.hypot(x1 - x0, y1 - y0) / A_FIL
        lin.append(f"G0 X{x0:.3f} Y{y0:.3f}")
        lin.append(f"G1 X{x1:.3f} Y{y1:.3f} E{e[0]:.5f}")

    t = paredes * W
    for k in range(int(round(lz / H))):
        lin.append(f"G0 Z{(k + 1) * H:.3f}")
        lin.append(";TYPE:WALL-OUTER")
        for p in range(paredes):
            d = (p + 0.5) * W
            q = [(d, d), (lx - d, d), (lx - d, ly - d), (d, ly - d), (d, d)]
            for a, b in zip(q[:-1], q[1:]):
                tramo(a[0], a[1], b[0], b[1])
        lin.append(f";TYPE:{tipo_relleno}")
        paso = W / rho
        for v in np.arange(t + paso / 2, (lx if k % 2 else ly) - t, paso):
            if k % 2:
                tramo(v, t, v, ly - t)
            else:
                tramo(t, v, lx - t, v)
    with open(ruta, "w") as f:
        f.write("\n".join(lin) + "\n")


def _caja_tets(lx, ly, lz, n=8):
    """Malla de la caja: solo importa que su frontera sea cerrada."""
    x, y, z = np.linspace(0, lx, n), np.linspace(0, ly, n), np.linspace(0, lz, n)
    V = np.stack(np.meshgrid(x, y, z, indexing="ij"), -1).reshape(-1, 3)
    idx = lambda i, j, k: (i * n + j) * n + k
    T = []
    for i, j, k in np.ndindex(n - 1, n - 1, n - 1):
        a = [idx(i + (m >> 2 & 1), j + (m >> 1 & 1), k + (m & 1)) for m in range(8)]
        T += [[a[0], a[1], a[3], a[7]], [a[0], a[3], a[2], a[7]], [a[0], a[2], a[6], a[7]],
              [a[0], a[6], a[4], a[7]], [a[0], a[4], a[5], a[7]], [a[0], a[5], a[1], a[7]]]
    return V, np.array(T)


def test_t8():
    print("=" * 70 + "\nT8  Mapa de material y ley de rigidez (sintético)\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    lx, ly, lz = 30.0, 30.0, 12.0
    V, T = _caja_tets(lx, ly, lz)
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, "bloque.gcode")
        for rho in (0.1, 0.2, 0.4, 1.0):
            _gcode_bloque(ruta, lx, ly, lz, rho)
            p = read_gcode_path_dense(ruta, resolution=0.2)
            muestrear, info = mapa_material(p, V, T, W, H)
            esperada = (p[:, 4].sum()) / (lx * ly * lz)
            comprobar(abs(info["rho_relleno"] / rho - 1) < 0.05,
                      f"rho={rho:.0%}: leído {info['rho_relleno']:.3f} (±5 %)")
            comprobar(abs(info["densidad_pieza"] / esperada - 1) < 0.02,
                      f"rho={rho:.0%}: masa {info['densidad_pieza']:.3f} frente a {esperada:.3f} (±2 %)")
            X = np.array([[0.05, 15.0, 6.0], [0.2, 0.2, 6.0], [15.0, 0.05, 6.0]])
            w_, s_, i_ = muestrear(X)[:3]
            comprobar((w_ + s_ + i_).min() > 0.9, f"rho={rho:.0%}: el borde no se diluye "
                      f"(densidad en superficie {(w_ + s_ + i_).min():.2f})")
            if rho == 1.0:
                X = np.random.default_rng(0).uniform([1, 1, 1], [lx - 1, ly - 1, lz - 1], (3000, 3))
                w_, s_, i_ = muestrear(X)[:3]
                t = w_ + s_ + i_
                comprobar(t.mean() >= 0.99 and t.min() >= 0.95,
                          f"macizo: densidad media {t.mean():.3f} (≥0.99), mínima {t.min():.3f} (≥0.95)")
        # Resultado independiente de la rejilla del material
        _gcode_bloque(ruta, lx, ly, lz, 0.2)
        p = read_gcode_path_dense(ruta, resolution=0.2)
        r = [mapa_material(p, V, T, W, H, res_mm=d)[1]["rho_relleno"] for d in (0.2, 0.3, 0.5)]
        comprobar(max(r) / min(r) - 1 < 0.05, f"rho estable con la rejilla: {np.round(r, 3).tolist()}")
        # Clasificación de trayectorias: puente y hueco son macizos
        tipos = {"Bridge": 2, "Internal Bridge": 2, "Bridge infill": 2, "Gap infill": 2,
                 "Sparse infill": 3, "Internal solid infill": 2, "Overhang wall": 1, "Skirt": -1}
        for nombre, esperado in tipos.items():
            _gcode_bloque(ruta, 8, 8, 0.4, 0.5, tipo_relleno=nombre, paredes=0)
            p = read_gcode_path_dense(ruta, resolution=1.0)
            got = int(p[0, 3]) if len(p) else -1
            comprobar(got == esperado, f"';TYPE:{nombre}' -> tipo {got}")
        # Coordenadas negativas (origen centrado)
        with open(ruta, "w") as f:
            f.write("G90\nM82\nG92 E0\nG0 Z0.2\n;TYPE:FILL\nG0 X-20 Y-20\nG1 X-10 Y-20 E1\n")
        comprobar(len(read_gcode_path_dense(ruta)) > 0, "lee coordenadas negativas")

    mat = json.load(open(os.path.join(MOTOR, "MATERIALES", "pla.json")))
    f = mat["material_filamento"]
    C = calcular_Cij(*f["E_xyz"], *f["nu_xyz"], *f["G_xyz"])
    lam_min = np.inf
    rhos = np.linspace(0.01, 1, 40)
    for nombre in ("grid", "triangles", "honeycomb", "rectilinear", "gyroid", "cubic"):
        F = factores(nombre, rhos)
        en_1 = [F[k][-1] for k in ("E_xy", "E_z", "G_z", "G_xy")]
        comprobar(np.allclose(en_1, 1.0), f"{nombre}: 100 % de relleno = macizo")
        for i_ in range(len(rhos)):
            lam_min = min(lam_min, np.linalg.eigvalsh(matriz_6x6(escalar_rigidez(
                C, F["E_xy"][i_], F["E_z"][i_], F["G_z"][i_], np.sqrt, F["G_xy"][i_]))).min())
    comprobar(lam_min > 0, f"rigidez definida positiva en todo el rango (λmin={lam_min:.2f})")
    return ok


L9, B9, H9 = 60.0, 12.0, 8.0     # viga en voladizo de T9


def _config_viga(gcode, stl):
    return {"archivos": {"input_gcode": gcode, "input_stl": stl},
            "malla": {"orden_elemento": 2, "rotacion_z_deg": 0},
            "condiciones_contorno": {
                "anclajes": [{"nombre": "pared", "tipo": "end", "cara": "X_min"}],
                "fuerzas": [{"nombre": "punta", "tipo": "end", "cara": "X_max", "vector_N": [0, 0, -20.0]}]}}


def _corre(cfg, mat, env=None, **cambios):
    """Prepara y resuelve una variante del config en un directorio temporal. Devuelve (despl, rho, densidad)."""
    import rutas
    c = json.loads(json.dumps(cfg))
    with tempfile.TemporaryDirectory(dir=rutas.TRABAJO) as tmp:
        for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
            c["archivos"][k] = os.path.join(tmp, n)
        c["malla"].update(cambios)
        ruta = os.path.join(tmp, "c.json")
        with open(ruta, "w") as f:
            json.dump(c, f)
        e = {**os.environ, **(env or {})}
        for cmd in (["prepara_pieza.py", "--config", ruta], ["resuelve.py", "--config", ruta, "--mat", mat]):
            r = subprocess.run([sys.executable] + cmd, cwd=MOTOR, capture_output=True, text=True, env=e)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or r.stdout)[-800:])
        with open(c["archivos"]["output_report"]) as f:
            d = json.load(f)["resultados"]["desplazamiento_total_max_mm"]
        from cache_caso import ruta as ruta_cache
        z = np.load(ruta_cache(c, "funciones_datos.npz"))
        return d, float(z["rho_relleno"]), float(z["densidad_pieza"])


def test_t9():
    print("=" * 70 + "\nT9  G-code -> desplazamiento (viga sintética, FEM)\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    import rutas
    from test_fallo import _stl_caja
    MAT = "MATERIALES/pla.json"
    tmp = os.path.join(rutas.TRABAJO, "_t9")
    os.makedirs(tmp, exist_ok=True)
    stl = os.path.join(tmp, "viga.stl")
    _stl_caja(stl, L9, B9, H9)

    def cfg(rho):
        g = os.path.join(tmp, f"viga_{int(100 * rho)}.gcode")
        if not os.path.exists(g):   # al 100 % el slicer imprime piel maciza, no relleno
            _gcode_bloque(g, L9, B9, H9, rho, tipo_relleno="SKIN" if rho >= 1 else "FILL")
        return _config_viga(g, stl)

    d_g, _, _ = _corre(cfg(1.0), MAT)
    d_f, _, _ = _corre(cfg(1.0), MAT, env={"LAMINAX_FORCE_SOLID": "1"})
    comprobar(abs(d_g / d_f - 1) < 0.01, f"G-code 100 %: {d_g:.4f} mm, macizo forzado {d_f:.4f} mm (±1 %)")

    res = {}
    for rho in (0.1, 0.2, 0.4):
        d, rho_leido, _ = _corre(cfg(rho), MAT)
        res[rho] = d
        comprobar(abs(rho_leido / rho - 1) < 0.05,
                  f"relleno {int(100 * rho)} %: rho leído {rho_leido:.3f} (±5 %), despl {d:.3f} mm")
    comprobar(d_g < res[0.4] < res[0.2] < res[0.1], "más relleno = más rígido (macizo < 40 < 20 < 10)")
    comprobar(res[0.1] / d_g > 1.5, f"distingue macizo de 10 %: factor {res[0.1] / d_g:.2f}")

    ds = [_corre(cfg(0.2), MAT, objetivo_malla_mm=h)[0] for h in (1.4, 1.0, 0.8)]
    comprobar(max(ds) / min(ds) - 1 < 0.04, f"estable con la malla: {np.round(ds, 3).tolist()} mm (±2 %)")
    ds = [_corre(cfg(0.2), MAT, res_campo_mm=r)[0] for r in (0.2, 0.3)]
    comprobar(abs(ds[0] / ds[1] - 1) < 0.02,
              f"estable con la rejilla del material: {np.round(ds, 3).tolist()} mm (±2 %)")
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
    return ok


if __name__ == "__main__":
    a = test_t8()
    b = test_t9() if "--rapido" not in sys.argv else True
    sys.exit(0 if a and b else 1)
