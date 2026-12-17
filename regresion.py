"""
regresion.py  —  Batería de regresión sobre piezas reales
=========================================================
Corre el pipeline completo en varias piezas y comprueba los INVARIANTES que nunca
deben romperse, independientemente de la pieza:

  - Alineación STL <-> G-code por debajo del umbral (la pieza se mapea bien).
  - Equilibrio global: reacción = carga aplicada (la solución es consistente).
  - Desplazamiento y factor de seguridad finitos y con sentido (sin NaN/inf).
  - Material depositado coherente con el volumen de la pieza (el mapa no pierde ni inventa masa).

Objetivo: dejar de descubrir fallos a mano, pieza a pieza. Si un tipo de pieza nuevo
NO pasa, lo sabes ANTES de publicar el cambio, y sabes exactamente qué falla.

Correr tras CUALQUIER cambio del pre-proceso o el solver:
    python regresion.py
Devuelve código de salida 0 si todo pasa, 1 si algo falla.
"""
import os
import sys
import json
import math
import subprocess

import numpy as np

from cache_caso import ruta as ruta_cache

PY = sys.executable
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import rutas  # noqa: E402
# Material por defecto: el construido desde literatura (ver calibrar.py --literatura).
# Se puede cambiar con:  python regresion.py --mat MATERIALES/otro.json
MAT = "MATERIALES/pla.json"
for _i, _a in enumerate(sys.argv):
    if _a == "--mat" and _i + 1 < len(sys.argv):
        MAT = sys.argv[_i + 1]

# (nombre, config). Añade aquí cada pieza nueva que quieras blindar.
CASOS = [
    ("Probeta de tracción (fina, maciza)", "config.json"),
    ("Viga cantilever (espesor normal)",   "config_viga_impresa.json"),
    ("Estantería / bandeja (paredes finas, semi-hueca)", "config_shelf1.json"),
    # Casos de la galería pública (config_ej_*): cubren escala distinta, STL girado y sucio,
    # pieza 4x simétrica, eslabones largos y un nudo con dos anclajes. Son los que se entregan,
    # así que son los que hay que blindar. (Los config_hanger1/config_brazo_dron antiguos
    # quedaron con rutas rancias al mover los STL a "STL/Ejemplos reales/".)
    ("Hanger (escala 0.75, carga por normal)", "config_ej_hanger.json"),
    ("Bracket (STL girado 114°, auto-intersecciones)", "config_ej_bracket.json"),
    ("Perfil 1515 (4x simétrico, rotación fijada)", "config_ej_perfil_1515.json"),
    ("Brazo de dron (voladizo, STL sucio, FoS de-singularizado)", "config_ej_brazo_dron.json"),
    ("Conector 3 vías (dos anclajes, tubos huecos)", "config_ej_conector.json"),
    ("Gancho macizo (el mapa debe leerlo como macizo)", "config_cmp_hook_macizo.json"),
    ("Gancho Grid 20 % (relleno real, ley en zona baja)", "config_cmp_hook_grid20.json"),
    # Bracket (STL girado + auto-intersecciones): mallado validado a mano; falta que el usuario
    # defina sus CC reales para añadirlo como caso end-to-end. Su config usa orientar_como_impresion.
]

UMBRAL_ALINEACION_MM = 2.0     # error medio STL<->G-code admisible
UMBRAL_EQUILIBRIO_PCT = 1.0    # desajuste reacción vs carga admisible
DENSIDAD_MAX = 1.15            # material depositado / volumen de la pieza
TIMEOUT_S = 180                # tope por paso: si lo supera, es un FALLO (no cuelga)


def _corre(cfg):
    # Salidas a un directorio propio: la regresión no debe pisar los informes de la galería.
    with open(os.path.join(AQUI, cfg)) as f:
        c = json.load(f)
    dest = os.path.join(rutas.RESULTADOS, "_regresion")
    os.makedirs(dest, exist_ok=True)
    for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
        c["archivos"][k] = os.path.join(dest, n)
    cfg = os.path.join(dest, "c.json")
    with open(cfg, "w") as f:
        json.dump(c, f)
    try:
        r1 = subprocess.run([PY, "prepara_pieza.py", "--config", cfg],
                            cwd=AQUI, capture_output=True, text=True, timeout=TIMEOUT_S)
        if r1.returncode != 0:
            return None, "prepara_pieza falló:\n" + (r1.stderr or r1.stdout)[-600:]
        r2 = subprocess.run([PY, "resuelve.py", "--config", cfg, "--mat", MAT],
                            cwd=AQUI, capture_output=True, text=True, timeout=TIMEOUT_S)
        if r2.returncode != 0:
            return None, "resuelve falló:\n" + (r2.stderr or r2.stdout)[-600:]
    except subprocess.TimeoutExpired:
        return None, f"no terminó en {TIMEOUT_S}s (pieza demasiado grande / solver no converge)"
    with open(os.path.join(AQUI, cfg)) as f:
        cfgj = json.load(f)
    with open(os.path.join(AQUI, cfgj["archivos"]["output_report"])) as f:
        rep = json.load(f)
    rep["_config"] = cfgj
    return rep, None


def _chequea(rep):
    fallos = []
    al = rep.get("modelo", {}).get("alineacion_stl_gcode", {}).get("error_medio_mm", 99.0)
    eq = rep.get("verificacion_equilibrio", {}).get("error_relativo_pct", 99.0)
    res = rep.get("resultados", {})
    d = res.get("desplazamiento_total_max_mm")
    fos = res.get("factor_seguridad_minimo")
    if al > UMBRAL_ALINEACION_MM:
        fallos.append(f"alineación {al:.2f} mm > {UMBRAL_ALINEACION_MM} mm")
    if eq > UMBRAL_EQUILIBRIO_PCT:
        fallos.append(f"equilibrio {eq:.2f}% > {UMBRAL_EQUILIBRIO_PCT}%")
    if d is None or not math.isfinite(d) or d <= 0:
        fallos.append(f"desplazamiento inválido ({d})")
    if fos is None or not math.isfinite(fos):
        fallos.append(f"FoS inválido ({fos})")
    dens = float(np.load(ruta_cache(rep["_config"], "funciones_datos.npz"))["densidad_pieza"])
    if not 0.01 < dens < DENSIDAD_MAX:
        fallos.append(f"material depositado = {dens:.2f}× el volumen de la pieza")
    return fallos, al, eq, d, fos


def main():
    print("=" * 72)
    print("LAMINAX — BATERÍA DE REGRESIÓN SOBRE PIEZAS REALES")
    print("=" * 72)
    todo_ok = True
    for nombre, cfg in CASOS:
        if not os.path.exists(os.path.join(AQUI, cfg)):
            print(f"  --  {nombre}: (no existe {cfg}, omitido)")
            continue
        rep, err = _corre(cfg)
        if err:
            print(f"  ❌ {nombre}\n       {err}")
            todo_ok = False
            continue
        fallos, al, eq, d, fos = _chequea(rep)
        if fallos:
            print(f"  ❌ {nombre}: " + "; ".join(fallos))
            todo_ok = False
        else:
            print(f"  ✅ {nombre}")
            print(f"       alineación {al:.2f} mm | equilibrio {eq:.2f}% | "
                  f"despl {d:.2f} mm | FoS {fos:.2f}")
    print("=" * 72)
    print("TODO VERDE ✅" if todo_ok else "HAY FALLOS ❌  (revisa arriba)")
    print("=" * 72)
    sys.exit(0 if todo_ok else 1)


if __name__ == "__main__":
    main()
