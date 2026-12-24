"""
T17 — Calibración inversa de las resistencias (calibrate.py)
===========================================================
Una probeta impresa es una estructura, no el material: su fuerza de rotura entre su sección no es la
resistencia del cordón. calibrate.py simula la probeta y escala las resistencias hasta reproducir la
rotura medida. Se comprueba con una probeta ASTM D638-IV maciza laminada con CuraEngine y una
rotura «medida» inventada (600 N):

  · con el material calibrado, LAMINAX predice esa rotura en esa probeta (±1 %);
  · solo cambian las resistencias en el plano, todas con el mismo factor; las de Z y los módulos no;
  · el material queda marcado como calibrado (se quita el aviso de material sin calibrar).
"""
import json
import os
import shutil
import subprocess
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.abspath(os.path.join(AQUI, ".."))
sys.path.insert(0, MOTOR)
import paths  # noqa: E402
sys.path.insert(0, os.path.join(MOTOR, "validation"))

F_MEDIDA = 600.0


def test():
    print("=" * 70 + "\nT17 Calibración inversa de las resistencias\n" + "=" * 70)
    import literature as L
    from slice_part import CURA
    if not os.path.exists(CURA):
        print("   (CuraEngine no está instalado: prueba omitida)")
        return True
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    tmp = os.path.join(paths.RESULTADOS, "_t17")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    try:
        caso = {"material": "ender3", "geom": "astm_iv", "patron": "grid", "relleno": 100}
        stl = os.path.join(tmp, "probeta.stl")
        L.probeta_stl(stl, "astm_iv")
        gcode = os.path.join(tmp, "probeta.gcode")
        L.laminar_caso(caso, stl, gcode)
        cfg = os.path.relpath(L.config_caso("T17", caso, stl, gcode, tmp), MOTOR)
        salida = os.path.relpath(os.path.join(tmp, "pla_cal.json"), MOTOR)
        plan = {"material_base": L.MAT, "salida_material": salida,
                "ensayos": [{"id": "A1", "fase": "A", "grupo": "plano", "config": cfg, "fuerza_rotura_N": F_MEDIDA},
                            {"id": "C1", "fase": "C", "config": cfg, "fuerza_rotura_N": F_MEDIDA}]}
        ensayos = os.path.join(tmp, "ensayos.json")
        with open(ensayos, "w") as f:
            json.dump(plan, f)
        r = subprocess.run([sys.executable, "calibrate.py", "--ensayos", ensayos], cwd=MOTOR,
                           capture_output=True, text=True)
        comprobar(r.returncode == 0, "calibrate.py termina" + ("" if r.returncode == 0 else f": {r.stdout[-300:]}{r.stderr[-300:]}"))
        if r.returncode != 0:
            return False
        with open(os.path.join(MOTOR, L.MAT)) as f:
            base = json.load(f)
        with open(os.path.join(MOTOR, salida)) as f:
            cal = json.load(f)
        with open(os.path.join(paths.RESULTADOS, "calibracion_reporte.json")) as f:
            rep = json.load(f)
        c = rep["fase_C"][0]
        comprobar(abs(c["error_pct"]) <= 1.0,
                  f"rotura predicha con el material calibrado: {c['F_rotura_predicha_N']:.0f} N "
                  f"(medida {F_MEDIDA:.0f} N, error {c['error_pct']:+.1f} %)")
        Rb, Rc = base["resistencias_rotura_MPa"], cal["resistencias_rotura_MPa"]
        ks = [Rc[k] / Rb[k] for k in ("X_T", "X_C", "Y_T", "Y_C", "S_XY")]
        comprobar(max(ks) - min(ks) < 0.002 * max(ks), f"un solo factor en el plano: {ks[0]:.3f}")
        comprobar(all(Rc[k] == Rb[k] for k in ("Z_T", "Z_C", "S_XZ", "S_YZ")), "las resistencias en Z no se tocan")
        comprobar(cal["material_filamento"] == base["material_filamento"], "los módulos no se tocan")
        comprobar(cal["_procedencia"]["metodo"] == "calibrado", "el material queda marcado como calibrado")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n   {'✅ PASA' if ok else '❌ FALLA'}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
