"""
T20 — La línea de comandos de principio a fin: new -> validate -> run sobre una viga sintética
(STL y G-code generados aquí, sin piezas de ejemplo). Comprueba que todo queda en la carpeta de
trabajo y que la flecha es la de una viga en voladizo maciza (±10 %; sale ~0,4 %).
"""
import json
import os
import shutil
import subprocess
import sys

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402
from test_failure import _stl_caja  # noqa: E402
from test_material import _gcode_bloque  # noqa: E402

CLI = [sys.executable, os.path.join(MOTOR, "laminax.py")]


def _cli(*args, cwd):
    return subprocess.run(CLI + list(args), cwd=cwd, capture_output=True, text=True)


def test():
    print("\n" + "=" * 70 + "\nT20: LÍNEA DE COMANDOS DE PRINCIPIO A FIN\n" + "=" * 70)
    ok = True

    def comprueba(cond, txt):
        nonlocal ok
        print(f"   {'✓' if cond else '✗'} {txt}")
        ok &= bool(cond)

    tmp = os.path.join(paths.TRABAJO, "_t20")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    L, B, Hh, F = 60.0, 10.0, 6.0, 20.0
    _stl_caja(os.path.join(tmp, "viga.stl"), L, B, Hh)
    _gcode_bloque(os.path.join(tmp, "viga.gcode"), L, B, Hh, rho=1.0, tipo_relleno="FILL", paredes=2)

    r = _cli("new", "viga", "--stl", "viga.stl", "--gcode", "viga.gcode", cwd=tmp)
    comprueba(r.returncode == 0, "new crea el proyecto")
    ruta = os.path.join(tmp, "viga.laminax.json")
    with open(ruta) as f:
        p = json.load(f)
    p["mesh"] = {"level": "coarse"}
    p["results"] = {"pdf_report": False, "output_dir": "resultados"}
    p["boundary_conditions"]["loads"][0]["force_N"] = [0.0, 0.0, -F]
    p["material"]["name"] = "pla_generic"
    with open(ruta, "w") as f:
        json.dump(p, f)

    r = _cli("validate", "viga.laminax.json", cwd=tmp)
    comprueba(r.returncode == 0 and "is valid" in r.stdout, "validate acepta el proyecto")
    malo = dict(p, mesh={"level": "ultra"})
    with open(os.path.join(tmp, "malo.laminax.json"), "w") as f:
        json.dump(malo, f)
    r = _cli("validate", "malo.laminax.json", cwd=tmp)
    comprueba(r.returncode == 2 and "mesh.level" in r.stderr and "Traceback" not in r.stderr,
              "validate rechaza un proyecto malo con un mensaje, sin traceback")

    r = _cli("run", "viga.laminax.json", cwd=tmp)
    if r.returncode != 0:
        print((r.stdout + r.stderr)[-2000:])
    comprueba(r.returncode == 0, "run termina sin errores")
    rep = os.path.join(tmp, "resultados", "reporte_resultados.json")
    comprueba(os.path.isfile(rep), "el reporte queda en results.output_dir")
    if os.path.isfile(rep):
        with open(rep) as f:
            d = json.load(f)["resultados"]["desplazamiento_total_max_mm"]
        E = 1350.0
        teo = F * L ** 3 / (3 * E * B * Hh ** 3 / 12)
        comprueba(0.9 < d / teo < 1.1, f"flecha {d:.3f} mm frente a viga de Euler {teo:.3f} mm (±10 %)")
    comprueba(not os.path.exists(os.path.join(MOTOR, "CACHE")) and not os.path.exists(os.path.join(MOTOR, "RESULTADOS")),
              "nada se escribe fuera de la carpeta de trabajo")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n   {'✅ PASA' if ok else '❌ FALLA'} T20")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
