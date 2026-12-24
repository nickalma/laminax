"""
T19 — Ajustes del proyecto (settings.py): validación, mensajes de error y traducción al motor.
Sin malla ni solver: tarda menos de un segundo.
"""
import copy
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import settings as A


def _falla_con(proyecto, *trozos):
    try:
        A.validar(proyecto, comprobar_archivos=False)
    except A.ErrorProyecto as e:
        texto = "\n".join(e.errores)
        return all(t in texto for t in trozos)
    return False


def test():
    print("\n" + "=" * 70 + "\nT19: AJUSTES DEL PROYECTO\n" + "=" * 70)
    ok = True

    def comprueba(cond, txt):
        nonlocal ok
        print(f"   {'✓' if cond else '✗'} {txt}")
        ok &= bool(cond)

    base = A.plantilla()
    p = A.validar(base, comprobar_archivos=False)
    comprueba(p["mesh"]["element_order"] == 2 and p["solver"]["method"] == "auto",
              "la plantilla valida y recibe los valores por defecto")

    c = A.a_config_motor(p, "/proyecto", "/salida")
    comprueba(c["archivos"]["input_stl"] == "/proyecto/part.stl"
              and c["archivos"]["output_report"].startswith("/salida"), "rutas relativas al proyecto")
    comprueba(c["malla"]["nivel_malla"] == 3 and c["malla"]["presupuesto_tets"] == 150_000,
              "mesh.level normal -> nivel 3, 150k elementos")
    comprueba(c["condiciones_contorno"]["anclajes"][0]["tipo"] == "end"
              and c["condiciones_contorno"]["fuerzas"][0]["vector_N"] == [0.0, 0.0, -100.0],
              "apoyos y cargas en el formato del motor")
    comprueba(A.avanzado(c, "ley_puentes") == [0.6, 1.3, 23.0] and A.avanzado(c, "precondicionador") == "gamg",
              "ajustes avanzados por defecto")

    q = copy.deepcopy(base)
    q["print"]["bridge_skin"] = False
    q["solver"] = {"method": "lu", "max_iterations": 50}
    q["boundary_conditions"]["supports"][0]["region"] = {"type": "box", "min": [0, 0, 0], "max": [1, 2, 3]}
    c = A.a_config_motor(A.validar(q, comprobar_archivos=False), "/p", "/s")
    comprueba(A.avanzado(c, "ley_puentes") is None and A.avanzado(c, "precondicionador") == "lu"
              and A.avanzado(c, "max_iteraciones") == 50, "los avanzados del proyecto llegan al motor")
    comprueba(c["condiciones_contorno"]["anclajes"][0]["coords"] == [0, 1, 0, 2, 0, 3],
              "caja min/max -> coords [x0, x1, y0, y1, z0, z1]")

    os.environ["LAMINAX_MAXIT"] = "7"
    comprueba(A.avanzado(c, "max_iteraciones") == 7, "la variable de entorno sigue valiendo para desarrollo")
    del os.environ["LAMINAX_MAXIT"]

    # Errores: todos a la vez, en inglés, con la ruta del ajuste
    malo = copy.deepcopy(base)
    malo["mesh"] = {"level": "ultra", "element_order": 3}
    malo["solver"] = {"max_iterations": -1, "preconditoner": "gamg"}
    malo["boundary_conditions"]["loads"][0]["force_N"] = [0, 0, 0]
    malo["boundary_conditions"]["supports"] = []
    comprueba(_falla_con(malo, "mesh.level", "mesh.element_order", "solver.max_iterations: must be at least",
                         "solver.preconditoner: unknown setting", "force is zero", "add at least one support"),
              "un proyecto con seis errores los lista todos")
    sin = copy.deepcopy(base)
    del sin["geometry"]["stl"]
    comprueba(_falla_con(sin, "geometry.stl: required"), "falta el STL")
    cus = copy.deepcopy(base)
    cus["mesh"] = {"level": "custom"}
    comprueba(_falla_con(cus, "surface_edge_mm: required"), "malla personalizada sin tamaño")
    comprueba(_falla_con({**base, "mesh": {"max_elements": True}}, "mesh.max_elements: must be a whole number"),
              "un booleano no pasa por número")
    comprueba(_falla_con({**base, "geometria": {}}, "geometria: unknown section"), "sección desconocida")

    comprueba(all(len(a.ayuda) > 10 and a.ayuda.endswith(".") for a in A.AJUSTES), "todos los ajustes tienen ayuda")
    comprueba(len(A.referencia_markdown().splitlines()) == len(A.AJUSTES) + 2, "referencia para la documentación")
    with open(os.path.join(A.AQUI, "docs", "settings.md"), encoding="utf-8") as f:
        comprueba(A.referencia_markdown() in f.read(),
                  "docs/settings.md al día (si falla: regenera con `laminax.py settings --write-docs`)")
    u = copy.deepcopy(base)
    u["boundary_conditions"]["supports"][0]["joint"] = {"type": "bolt", "bearing_limit_MPa": -3, "tensile_limit_MPa": 5}
    comprueba(_falla_con(u, "bearing_limit_MPa: must be a positive number", "tensile_limit_MPa: not used by a 'bolt'"),
              "campos de la unión comprobados")
    sin = copy.deepcopy(base)
    sin["boundary_conditions"] = {"supports": [], "loads": [{"name": "x"}]}
    comprueba(_falla_con(sin, "add at least one support")
              and A.validar(sin, comprobar_archivos=False, solo_malla=True)["boundary_conditions"]["supports"] == [],
              "se puede mallar sin apoyos ni cargas (y analizar no)")
    print(f"\n   {'✅ PASA' if ok else '❌ FALLA'} T19")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
