"""
T21 — Ficheros y proyectos malos: cada uno debe pararse ANTES de mallar, con un mensaje que diga qué
pasa, y nunca con un traceback. Todo se genera aquí; tarda unos segundos.
"""
import json
import os
import shutil
import struct
import subprocess
import sys

import numpy as np

MOTOR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paths  # noqa: E402
import settings  # noqa: E402
from checks import comprobar, estimar_memoria  # noqa: E402
from test_failure import _stl_caja  # noqa: E402
from test_material import _gcode_bloque  # noqa: E402


def test():
    print("\n" + "=" * 70 + "\nT21: BAD FILES AND PROJECTS (pre-checks, errors without traceback)\n" + "=" * 70)
    ok = True

    def comprueba(cond, txt):
        nonlocal ok
        print(f"   {'✓' if cond else '✗'} {txt}")
        ok &= bool(cond)

    t = os.path.join(paths.TRABAJO, "_t21")
    shutil.rmtree(t, ignore_errors=True)
    os.makedirs(t)
    _stl_caja(os.path.join(t, "viga.stl"), 60, 10, 6)
    _gcode_bloque(os.path.join(t, "viga.gcode"), 60, 10, 6, 0.3)
    _gcode_bloque(os.path.join(t, "otra.gcode"), 20, 20, 20, 0.3)

    def caso(**cambios):
        p = settings.plantilla("x", "viga.stl", "viga.gcode")
        for k, v in cambios.items():
            p[k] = {**p.get(k, {}), **v} if isinstance(v, dict) else v
        return comprobar(settings.validar(p, t), t)

    e, a, info = caso()
    comprueba(not e and not a and info["gcode_capas"] == 30, f"the good part passes without warnings ({info['gcode_capas']} layers)")
    comprueba(abs(info["stl_mm"][0] - 60) < 1e-6 and abs(info["gcode_mm"][0] - 59.2) < 0.5, "dimensions of the STL and of what is printed")

    e, _, _ = caso(print={"gcode": "otra.gcode"})
    comprueba(any("not look like the same part" in x for x in e), "G-code of another part")

    with open(os.path.join(t, "viga.gcode")) as f:
        g = f.read()
    with open(os.path.join(t, "pulgadas.gcode"), "w") as f:
        f.write("G20\n" + g)
    e, _, _ = caso(print={"gcode": "pulgadas.gcode"})
    comprueba(any("inches" in x for x in e), "G-code in inches")

    with open(os.path.join(t, "sin_tipos.gcode"), "w") as f:
        f.write("\n".join(l for l in g.splitlines() if not l.startswith(";TYPE")))
    e, _, _ = caso(print={"gcode": "sin_tipos.gcode"})
    comprueba(any("TYPE" in x for x in e), "G-code without ;TYPE: comments -> error")

    with open(os.path.join(t, "falda.gcode"), "w") as f:      # falda lejos de la pieza: no cuenta
        f.write(";TYPE:SKIRT\nG1 X-40 Y-40 E1\nG1 X120 Y60 E2\nG92 E0\n" + g)
    e, a, _ = caso(print={"gcode": "falda.gcode"})
    comprueba(not e and not a, "a skirt away from the part does not change the printed box")

    with open(os.path.join(t, "dos.gcode"), "w") as f:
        mitad = len(g) // 2
        f.write("T0\n" + g[:mitad] + "\nT1\n" + g[mitad:])
    _, a, _ = caso(print={"gcode": "dos.gcode"})
    comprueba(any("2 extruders" in x for x in a), "two extruders -> warning")

    with open(os.path.join(t, "corto.gcode"), "w") as f:
        f.write(";TYPE:WALL-OUTER\nG28\nG1 X10 Y10 F3000\n")
    e, _, _ = caso(print={"gcode": "corto.gcode"})
    comprueba(any("no extrusion" in x for x in e), "G-code without extrusions")


    with open(os.path.join(t, "vacio.stl"), "w") as f:
        f.write("solid x\nendsolid x\n")
    e, _, _ = caso(geometry={"stl": "vacio.stl"})
    comprueba(any("0 triangles" in x for x in e), "empty STL")
    with open(os.path.join(t, "basura.stl"), "wb") as f:
        f.write(b"\x89PNG not an stl at all" * 3)
    e, _, _ = caso(geometry={"stl": "basura.stl"})
    comprueba(any("not an STL" in x for x in e), "file that is not an STL")

    import pyvista as pv
    pv.Box(bounds=(0, 60, 0, 10, 0, 6)).triangulate().save(os.path.join(t, "ascii.stl"), binary=False)
    caras = {"supports": [{"region": {"type": "faces", "triangles": [0, 1]}}],
             "loads": [{"region": {"type": "end", "face": "X_max"}, "force_N": [0, 0, -10]}]}
    e, _, _ = caso(geometry={"stl": "ascii.stl"}, boundary_conditions=caras)
    comprueba(any("binary STL" in x for x in e), "faces picked on an ASCII STL")
    caras["supports"][0]["region"]["triangles"] = [0, 999]
    e, _, _ = caso(boundary_conditions=caras)
    comprueba(any("triangle 999 does not exist" in x for x in e), "triangle outside the STL")

    fuera = {"supports": [{"region": {"type": "box", "min": [100, 0, 0], "max": [120, 10, 6]}}],
             "loads": [{"region": {"type": "cylinder", "center": [30, 50, 3], "radius": 2, "axis": "Z"},
                        "force_N": [0, 0, -10]}]}
    e, _, _ = caso(boundary_conditions=fuera)
    comprueba(any("box does not touch" in x for x in e) and any("cylinder does not touch" in x for x in e),
              "box and cylinder outside the part")

    # La misma viga girada 45° en planta: el extremo X_min de su caja envolvente es una arista.
    with open(os.path.join(t, "viga.stl"), "rb") as f:
        d = bytearray(f.read())
    c_, s_ = np.cos(np.pi / 4), np.sin(np.pi / 4)
    for i in range(struct.unpack("<I", d[80:84])[0]):
        o = 84 + 50 * i
        v = list(struct.unpack("<12f", d[o:o + 48]))
        for j in range(4):
            x, y = v[3 * j], v[3 * j + 1]
            v[3 * j], v[3 * j + 1] = c_ * x - s_ * y, s_ * x + c_ * y
        d[o:o + 48] = struct.pack("<12f", *v)
    with open(os.path.join(t, "girada.stl"), "wb") as f:
        f.write(d)
    e, _, _ = caso(geometry={"stl": "girada.stl"})
    comprueba(any("is an edge or a corner" in x for x in e), "end that is an edge in the rotated STL")

    gdl, mem = estimar_memoria(58195, 2)
    comprueba(abs(gdl / 271719 - 1) < 0.01 and 0.9 < mem / (1007 * 2 ** 20) < 1.3,
              f"estimated memory {mem / 2 ** 20:.0f} MB for the case measured at 1007 MB")
    e, _, _ = caso(mesh={"level": "custom", "surface_edge_mm": 0.3, "max_elements": 5_000_000})
    comprueba(any("memory" in x for x in e), "mesh that does not fit in memory")

    # Por la línea de comandos: código 2 y sin traceback
    p = settings.plantilla("malo", "vacio.stl", "corto.gcode")
    with open(os.path.join(t, "malo.laminax.json"), "w") as f:
        json.dump(p, f)
    r = subprocess.run([sys.executable, os.path.join(MOTOR, "laminax.py"), "run", "malo.laminax.json"],
                       cwd=t, capture_output=True, text=True)
    comprueba(r.returncode == 2 and "cannot be analysed" in r.stderr and "Traceback" not in r.stderr + r.stdout,
              "run stops with code 2, no traceback")

    # Un error dentro del motor: mensaje corto y el detalle en last_error.log
    cfg = {"archivos": {"input_stl": os.path.join(t, "viga.stl"), "input_gcode": os.path.join(t, "corto.gcode"),
                        "output_report": os.path.join(t, "r.json"), "output_xdmf": os.path.join(t, "r.xdmf")},
           "malla": {}}
    with open(os.path.join(t, "c.json"), "w") as f:
        json.dump(cfg, f)
    r = subprocess.run([sys.executable, "prepare_part.py", "--config", os.path.join(t, "c.json")], cwd=MOTOR,
                       capture_output=True, text=True, env={**os.environ, "LAMINAX_DEBUG": ""})
    comprueba(r.returncode != 0 and "LAMINAX stopped" in r.stderr and "Traceback" not in r.stderr
              and os.path.isfile(paths.REGISTRO_ERROR), "internal engine error: short message + last_error.log")

    shutil.rmtree(t, ignore_errors=True)
    print(f"\n   {'✅ PASS' if ok else '❌ FAIL'} T21")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
