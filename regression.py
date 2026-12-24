"""
regression.py  —  Regression run on the example parts
=====================================================
Runs every project in examples/ end to end and checks:

  - the invariants that must hold for any part: STL <-> G-code alignment, global equilibrium
    (reaction = applied load), finite displacement and FoS, deposited material consistent with the
    part volume;
  - that displacement and FoS have not drifted from examples/reference.json (written by gallery.py).

Run it after any change to the pre-processing or the solver:
    python regression.py               # all examples
    python regression.py wall_hook     # one
Exit code 0 if everything passes, 1 otherwise. Results go to .work/_regression and never touch
the gallery results.
"""
import json
import math
import os
import subprocess
import sys

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import paths  # noqa: E402
from case_cache import ruta as ruta_cache  # noqa: E402

PY = sys.executable
EJEMPLOS = os.path.join(AQUI, "examples")
REFERENCIA = os.path.join(EJEMPLOS, "reference.json")

UMBRAL_ALINEACION_MM = 2.0     # error medio STL<->G-code admisible
UMBRAL_EQUILIBRIO_PCT = 1.0    # desajuste reacción vs carga admisible
DENSIDAD_MAX = 1.15            # material depositado / volumen de la pieza
DERIVA_DESPL_PCT = 3.0         # cambio admisible frente a la referencia
# El FoS es local y depende de la malla, que no sale idéntica en Linux y en macOS: cambiar la arista un 3 %
# en el mismo ordenador ya lo mueve hasta un 7,5 % (lever_arm) y el desplazamiento solo un 0,3 %.
DERIVA_FOS_PCT = 10.0
TIMEOUT_S = 600                # tope por pieza: si lo supera, es un FALLO (no cuelga)


def ejemplos():
    """Proyectos de examples/<nombre>/<nombre>.laminax.json, en orden alfabético."""
    out = []
    for n in sorted(os.listdir(EJEMPLOS)):
        p = os.path.join(EJEMPLOS, n, n + ".laminax.json")
        if os.path.isfile(p):
            out.append((n, p))
    return out


def correr(proyecto, salida, **cambios):
    """Copia el proyecto con rutas absolutas y salida propia, lo corre y devuelve (informe, cache npz).
    cambios: {"mesh.level": "coarse", ...} para variantes."""
    with open(proyecto) as f:
        p = json.load(f)
    base = os.path.dirname(proyecto)
    p["geometry"]["stl"] = os.path.join(base, p["geometry"]["stl"])
    p["print"]["gcode"] = os.path.join(base, p["print"]["gcode"])
    p.setdefault("results", {})["output_dir"] = salida
    for clave, valor in cambios.items():
        sec, k = clave.split(".")
        p.setdefault(sec, {})[k] = valor
    os.makedirs(salida, exist_ok=True)
    ruta = os.path.join(salida, os.path.basename(proyecto))
    with open(ruta, "w") as f:
        json.dump(p, f, indent=1)
    env = dict(os.environ, OMPI_MCA_btl=os.environ.get("OMPI_MCA_btl", "self,vader"))
    r = subprocess.run([PY, os.path.join(AQUI, "laminax.py"), "run", ruta], capture_output=True, text=True,
                       timeout=TIMEOUT_S, env=env, cwd=AQUI)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-800:])
    with open(os.path.join(salida, "results_report.json")) as f:
        rep = json.load(f)
    with open(os.path.join(salida, "engine_config.json")) as f:
        npz = np.load(ruta_cache(json.load(f), "material_fields.npz"))
    return rep, npz


def invariantes(rep, npz):
    fallos = []
    al = rep["model"]["stl_gcode_alignment"]["mean_error_mm"]
    eq = rep["equilibrium_check"]["relative_error_pct"]
    d = rep["results"].get("max_displacement_mm")
    fos = rep["results"].get("safety_factor_min")
    dens = float(npz["part_density"])
    if al > UMBRAL_ALINEACION_MM:
        fallos.append(f"alignment {al:.2f} mm > {UMBRAL_ALINEACION_MM} mm")
    if eq > UMBRAL_EQUILIBRIO_PCT:
        fallos.append(f"equilibrium {eq:.2f} % > {UMBRAL_EQUILIBRIO_PCT} %")
    if d is None or not math.isfinite(d) or d <= 0:
        fallos.append(f"invalid displacement ({d})")
    if fos is None or not math.isfinite(fos):
        fallos.append(f"invalid FoS ({fos})")
    if not 0.01 < dens < DENSIDAD_MAX:
        fallos.append(f"deposited material = {dens:.2f}× the part volume")
    return fallos


def _deriva(a, b):
    return 100.0 * abs(a - b) / max(abs(b), 1e-9)


def main():
    pedidos = sys.argv[1:]
    ref = json.load(open(REFERENCIA)) if os.path.exists(REFERENCIA) else {}
    print("=" * 72)
    print("LAMINAX — regression run on the example parts")
    print("=" * 72)
    ok = True
    for nombre, proyecto in ejemplos():
        if pedidos and nombre not in pedidos:
            continue
        try:
            rep, npz = correr(proyecto, os.path.join(paths.TRABAJO, "_regression", nombre))
        except (RuntimeError, subprocess.TimeoutExpired) as e:
            print(f"  ❌ {nombre}\n       {str(e)[-400:]}")
            ok = False
            continue
        fallos = invariantes(rep, npz)
        r = rep["results"]
        d, fos = r["max_displacement_mm"], r["safety_factor_min"]
        if nombre in ref:
            dd, df = _deriva(d, ref[nombre]["displacement_mm"]), _deriva(fos, ref[nombre]["fos"])
            if dd > DERIVA_DESPL_PCT:
                fallos.append(f"displacement {d:.3f} mm drifted {dd:.1f} % from the reference")
            if df > DERIVA_FOS_PCT:
                fallos.append(f"FoS {fos:.2f} drifted {df:.1f} % from the reference")
        else:
            fallos.append("no reference value (run gallery.py)")
        print(f"  {'❌' if fallos else '✅'} {nombre}: displacement {d:.3f} mm | FoS {fos:.2f} | "
              f"equilibrium {rep['equilibrium_check']['relative_error_pct']:.2f} %")
        for f in fallos:
            print(f"       {f}")
        ok = ok and not fallos
    print("=" * 72)
    print("ALL GREEN ✅" if ok else "FAILURES ❌ (see above)")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
