"""
T13 — Lector de G-code frente a lo que se le pidió al slicer.
Lamina piezas sencillas con OrcaSlicer y CuraEngine (los que hay instalados) con ajustes conocidos
y comprueba que el lector mide lo mismo: grosor de pared, capas macizas, densidad, ángulo y patrón
del relleno, dirección de la pared y conservación de masa. También casos especiales: arcos, capa
adaptativa, modo jarrón y varias piezas en la cama.

Uso:  python verification/test_reader.py          (unos minutos; salta un slicer si no está)
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

import numpy as np

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from material import campo_material_gcode, mapa_material
from infill import clasificar_patron, detectar_patron, normalizar_patron
from test_material import _caja_tets

from slicers import orcaslicer, orca_perfiles  # noqa: E402

ORCA = orcaslicer() or ""          # sin OrcaSlicer, las pruebas que lo usan se saltan
PERFILES = orca_perfiles() or ""
L = (40.0, 40.0, 12.0)


def _stl(ruta, forma="caja"):
    import pyvista as pv
    if forma == "caja":
        m = pv.Box(bounds=(0, L[0], 0, L[1], 0, L[2]))
    elif forma == "esfera":
        m = pv.Sphere(radius=15, center=(0, 0, 15), theta_resolution=60, phi_resolution=60)
    elif forma == "vaso":
        m = pv.Cylinder(center=(0, 0, 15), direction=(0, 0, 1), radius=15, height=30, resolution=80)
    m.triangulate().save(ruta)


def orca(stl, carpeta, **proceso):
    if not (ORCA and PERFILES):
        return None
    maq = {"type": "machine", "name": "lmx_x1c", "from": "User", "inherits": "Bambu Lab X1 Carbon 0.4 nozzle",
           "instantiation": "true", "layer_change_gcode": "G92 E0\n;LAYER_CHANGE"}
    pro = {"type": "process", "name": "lmx_prueba", "from": "User", "inherits": "0.20mm Standard @BBL X1C",
           "instantiation": "true", "compatible_printers": ["lmx_x1c", "Bambu Lab X1 Carbon 0.4 nozzle"],
           "enable_arc_fitting": "0", "skirt_loops": "0", "brim_type": "no_brim"}
    pro.update({k: str(v) for k, v in proceso.items()})
    for nombre, d in (("maq.json", maq), ("pro.json", pro)):
        with open(os.path.join(carpeta, nombre), "w") as f:
            json.dump(d, f)
    salida = os.path.join(carpeta, "out")
    shutil.rmtree(salida, ignore_errors=True)
    stls = stl if isinstance(stl, list) else [stl]
    r = subprocess.run([ORCA, "--slice", "0", "--arrange", "1",
                        "--load-settings", f"{carpeta}/maq.json;{carpeta}/pro.json",
                        "--load-filaments", f"{PERFILES}/filament/Bambu PLA Basic @BBL X1C.json",
                        "--outputdir", salida] + stls, capture_output=True, text=True, timeout=300)
    g = os.path.join(salida, "plate_1.gcode")
    if r.returncode != 0 or not os.path.exists(g):
        raise RuntimeError("OrcaSlicer falló:\n" + (r.stdout + r.stderr)[-500:])
    return g


def cura(stl, carpeta, relleno=20, patron="grid", perimetros=3, extra=None):
    from slice_part import CURA, laminar
    if not CURA:
        return None
    g = os.path.join(carpeta, "cura.gcode")
    laminar(stl, g, relleno=relleno, patron=patron, perimetros=perimetros, ajustes_extra=extra)
    return g


def _cab(g, clave):
    with open(g, errors="ignore") as f:
        m = re.search(rf"(?m)^;\s*{clave}\s*=\s*([^\n]+)$", f.read())
    return m.group(1).strip() if m else None


def leer(g, forma=(0, 0, 0)):
    """Lector completo sobre la caja: devuelve medidas comparables con los ajustes."""
    campo = campo_material_gcode(g, res_fondo=1.0, scan_res=0.2)
    p = campo["puntos_pieza"]
    w, h = campo["w_cordon"], campo["h_capa"]
    x0, y0 = campo["part_min"][:2] - w / 2
    V, T = _caja_tets(*L)
    V = V + [x0, y0, 0.0]
    muestrear, info = mapa_material(p, V, T, w, h)
    # Pared: integral de la fracción de pared desde la cara x=0 hacia dentro, a media altura
    xs = np.linspace(0.02, 6, 300)
    a, b, _ = muestrear(np.c_[x0 + xs, np.full_like(xs, y0 + L[1] / 2), np.full_like(xs, L[2] / 2)])[:3]
    pared = float(np.trapezoid(a, xs))
    # Pieles: integral de la fracción de piel en Z en el centro (abajo y arriba)
    zs = np.linspace(0.01, L[2] - 0.01, 600)
    _, s, _ = muestrear(np.c_[np.full_like(zs, x0 + L[0] / 2), np.full_like(zs, y0 + L[1] / 2), zs])[:3]
    abajo = float(np.trapezoid(s[zs < L[2] / 2], zs[zs < L[2] / 2]))
    arriba = float(np.trapezoid(s[zs >= L[2] / 2], zs[zs >= L[2] / 2]))
    # Dirección de la pared en la cara x=0: debe ir a lo largo de Y (±90°)
    cx, cy, cz = campo["ejes"]
    from scipy.interpolate import RegularGridInterpolator as RGI
    q = np.array([[x0 + 0.5, y0 + L[1] / 2, L[2] / 2]])
    s2 = RGI((cx, cy, cz), campo["s2"].reshape(campo["shape"]), bounds_error=False, fill_value=None)(q)[0]
    c2 = RGI((cx, cy, cz), campo["c2"].reshape(campo["shape"]), bounds_error=False, fill_value=None)(q)[0]
    ang_pared = float(np.degrees(0.5 * np.arctan2(s2, c2)))
    detectado, _datos = clasificar_patron(p)
    return {"w": w, "h": h, "pared": pared, "abajo": abajo, "arriba": arriba, "rho": info["rho_relleno"],
            "angulo_relleno": float(np.degrees(campo["theta_relleno"])), "angulo_pared": ang_pared,
            "detectado": detectado, "declarado": detectar_patron(g), "masa": info["densidad_pieza"]}


def _balance_relleno(g):
    """Densidad de la fase de relleno por balance de masa, sin el mapa (referencia independiente)."""
    from gcode import read_gcode_path_dense
    p = read_gcode_path_dense(g, resolution=5.0)
    v, t = p[:, 4], p[:, 3]
    return float(v[t == 3].sum() / (L[0] * L[1] * L[2] - v[(t == 1) | (t == 2)].sum()))


def test():
    print("=" * 70 + "\nT13  Lector de G-code frente a los ajustes del slicer\n" + "=" * 70)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}", flush=True)

    tmp = tempfile.mkdtemp(prefix="lmx_lector_")
    caja = os.path.join(tmp, "caja.stl")
    _stl(caja)
    try:
        # ---------- OrcaSlicer: estructura ----------
        if ORCA and PERFILES:
            print("-- OrcaSlicer: paredes, pieles, densidad, ángulo y dirección")
            for loops, capas, dens, ang in ((2, 3, 15, 45), (4, 6, 40, 0)):
                g = orca(caja, tmp, wall_loops=loops, top_shell_layers=capas, bottom_shell_layers=capas,
                         sparse_infill_density=f"{dens}%", sparse_infill_pattern="grid", infill_direction=ang)
                r = leer(g)
                ws = [float(_cab(g, k) or 0) for k in ("outer_wall_line_width", "inner_wall_line_width")]
                lw = float(_cab(g, "line_width") or 0) or 1.125 * float(_cab(g, "nozzle_diameter") or 0.4)
                ws = [x if x > 0 else lw for x in ws]
                # sección real del cordón: rectángulo con extremos redondeados, w·h − (1−π/4)·h²
                esperado = sum((ws[0] if i == 0 else ws[1]) - (1 - np.pi / 4) * r["h"] for i in range(loops))
                comprobar(abs(r["pared"] / esperado - 1) < 0.12,
                          f"{loops} perímetros: pared {r['pared']:.2f} mm, esperado {esperado:.2f} (±12 %)")
                comprobar(abs(r["abajo"] - capas * r["h"]) <= 0.6 * r["h"] + 0.05 and abs(r["arriba"] - capas * r["h"]) <= 0.6 * r["h"] + 0.05,
                          f"{capas}+{capas} capas macizas: {r['abajo']:.2f} / {r['arriba']:.2f} mm, esperado {capas * r['h']:.2f}")
                bal = _balance_relleno(g)
                comprobar(abs(r["rho"] / bal - 1) < 0.08,
                          f"relleno {dens} %: leído {r['rho']:.3f}, balance de masa {bal:.3f} (±8 %)")
                d = abs(((r["angulo_relleno"] - ang) + 45) % 90 - 45)
                comprobar(d < 5, f"ángulo del relleno {r['angulo_relleno']:.0f}°, pedido {ang}° (±5°, módulo 90)")
                comprobar(abs(abs(r["angulo_pared"]) - 90) < 10, f"pared en la cara X: dirección {r['angulo_pared']:.0f}° (esperado ±90°)")
            print("-- OrcaSlicer: patrones (declarado y deducido de las trayectorias)")
            for pat in ("grid", "rectilinear", "triangles", "cubic", "gyroid", "honeycomb", "crosshatch", "tri-hexagon"):
                g = orca(caja, tmp, wall_loops=2, sparse_infill_density="20%", sparse_infill_pattern=pat)
                r = leer(g)
                esperado, _ = normalizar_patron(pat)
                comprobar(r["declarado"] == pat, f"{pat}: declarado en el G-code '{r['declarado']}'")
                comprobar(r["detectado"] == esperado, f"{pat}: deducido de las trayectorias '{r['detectado']}' (esperado '{esperado}')")
            # Limitación conocida: en una caja, los anillos de concentric tienen las mismas dos
            # direcciones que una rejilla. Solo importa si el G-code no declara el patrón.
            g = orca(caja, tmp, wall_loops=2, sparse_infill_density="20%", sparse_infill_pattern="concentric")
            print(f"   ⚠ concentric: deducido '{leer(g)['detectado']}' (limitación conocida, no cuenta)")
            print("-- OrcaSlicer: casos especiales")
            g0 = orca(caja, tmp, wall_loops=2, sparse_infill_density="20%")
            r0 = leer(g0)
            g1 = orca(caja, tmp, wall_loops=2, sparse_infill_density="20%", enable_arc_fitting=1)
            n_arcos = sum(1 for l in open(g1, errors="ignore") if l.startswith(("G2 ", "G3 ")))
            r1 = leer(g1)
            comprobar(n_arcos > 0 and abs(r1["masa"] / r0["masa"] - 1) < 0.02 and abs(r1["rho"] / r0["rho"] - 1) < 0.03,
                      f"arcos G2/G3 ({n_arcos}): masa {r1['masa']:.3f} frente a {r0['masa']:.3f} sin arcos")
            caja2 = os.path.join(tmp, "caja2.stl")
            shutil.copy(caja, caja2)
            try:
                g2 = orca([caja, caja2], tmp, wall_loops=2, sparse_infill_density="20%")
                campo_material_gcode(g2)
                comprobar(False, "varias piezas en la cama: no se detectó")
            except ValueError as e:
                comprobar("separate parts" in str(e), "varias piezas en la cama: se rechaza con un mensaje claro")
            vaso = os.path.join(tmp, "vaso.stl")
            _stl(vaso, "vaso")
            gv = orca(vaso, tmp, spiral_mode=1)
            cv = campo_material_gcode(gv)
            comprobar(0.15 < cv["h_capa"] < 0.25 and 0.3 < cv["w_cordon"] < 0.6,
                      f"modo jarrón: capa {cv['h_capa']:.2f} mm y cordón {cv['w_cordon']:.2f} mm")
        else:
            print("   -- OrcaSlicer no está instalado: se salta")

        # ---------- CuraEngine ----------
        if cura(caja, tmp, relleno=20, patron="grid", perimetros=2) is not None:
            print("-- CuraEngine: paredes y patrones")
            for per in (2, 4):
                g = cura(caja, tmp, relleno=20, patron="grid", perimetros=per)
                r = leer(g)
                comprobar(abs(r["pared"] / (per * 0.4) - 1) < 0.12, f"{per} perímetros: pared {r['pared']:.2f} mm, esperado {per * 0.4:.2f}")
            for pat in ("grid", "lines", "triangles", "cubic", "gyroid", "zigzag", "trihexagon"):
                g = cura(caja, tmp, relleno=20, patron=pat, perimetros=2)
                r = leer(g)
                esperado, _ = normalizar_patron(pat)
                comprobar(r["declarado"] == pat, f"{pat}: declarado '{r['declarado']}'")
                comprobar(r["detectado"] == esperado, f"{pat}: deducido '{r['detectado']}' (esperado '{esperado}')")
            esfera = os.path.join(tmp, "esfera.stl")
            _stl(esfera, "esfera")
            g = cura(esfera, tmp, relleno=100, patron="grid", perimetros=2,
                     extra={"adaptive_layer_height_enabled": "true", "adaptive_layer_height_variation": 0.1})
            campo = campo_material_gcode(g)
            p = campo["puntos_pieza"]
            alturas = np.diff(np.unique(np.round(p[:, 2], 3)))
            import pyvista as pv
            import tetgen
            sup = pv.read(esfera)
            centro = campo["part_min"] + (campo["part_max"] - campo["part_min"]) / 2
            tg = tetgen.TetGen(sup.translate(centro - np.array(sup.center)).triangulate())
            tg.tetrahedralize(order=1, mindihedral=10)
            V = np.asarray(tg.grid.points)
            T = tg.grid.cells_dict[10]
            muestrear, info = mapa_material(p, V, T, campo["w_cordon"], campo["h_capa"])
            X = centro + np.random.default_rng(0).uniform(-8, 8, (3000, 3))
            X = X[np.linalg.norm(X - centro, axis=1) < 10]
            a, b, c = muestrear(X)[:3]
            dens = a + b + c
            # Sin bandas: el 99 % de los puntos por encima de 0,95 y ninguno por debajo de 0,92 (quedan
            # puntos sueltos al 94 % en los giros de los cordones). Con cada capa metida en una sola
            # rebanada de la rejilla había bandas enteras al 80 %.
            p1 = float(np.percentile(dens, 1))
            comprobar(p1 > 0.95 and dens.min() > 0.92 and abs(info["densidad_pieza"] - 1) < 0.03,
                      f"capa adaptativa ({alturas.min():.2f}-{alturas.max():.2f} mm), esfera maciza: densidad "
                      f"percentil 1 {p1:.3f} (≥0.95), mínima {dens.min():.3f} (≥0.92), masa {info['densidad_pieza']:.3f}")
        else:
            print("   -- CuraEngine no está instalado: se salta")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
