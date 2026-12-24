"""
Runner del banco de VERIFICACIÓN de LAMINAX.
Ejecuta todos los tests analíticos (independientes de calibración) y resume.

Uso:
  python verification/run_all.py            # todo (más de media hora)
  python verification/run_all.py T1-T9      # solo un tramo
  python verification/run_all.py T10-T13 T2
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths  # noqa: F401,E402  (carpeta de trabajo y caché JIT antes que dolfinx)
import test_engine
import test_rotation
import test_thermal
import test_advanced
import test_kirsch
import test_material
import test_failure
import test_infill
import test_regions
import test_reader
import test_viewer
import test_layers
import test_mesh
import test_calibration
import test_bridges
import test_settings
import test_cli
import test_checks
import test_server

if __name__ == "__main__":
    print("\n" + "#" * 70)
    print("#  LAMINAX VERIFICATION BENCH  —  engine vs analytical solutions")
    print("#" * 70)

    pruebas = [
        ("T1 Bar in uniaxial tension", test_engine.test_traccion),
        ("T2 Cantilever beam (bending)", test_engine.test_cantilever),
        ("T3 Rotation of the stiffness C", test_rotation.test),
        ("T4 Thermoelasticity", test_thermal.test),
        ("T5 Manufactured solution (MMS)", test_advanced.test_mms),
        ("T6 Off-axis tension", test_advanced.test_offaxis),
        ("T7 Plate with a hole (Kirsch)", test_kirsch.test_kirsch),
        ("T8 Material map and stiffness law", test_material.test_t8),
        ("T9 G-code → displacement", test_material.test_t9),
        ("T10 Part safety factor", test_failure.test),
        ("T11 Computed infill laws", test_infill.test),
        ("T12 Regions picked on the STL", test_regions.test),
        ("T13 G-code reader against the slicer", test_reader.test),
        ("T14 Interface viewer format", test_viewer.test),
        ("T15 Alternating skins as a two-ply laminate", test_layers.test),
        ("T16 Volume mesh reproduces the STL", test_mesh.test),
        ("T17 Inverse calibration of strengths", test_calibration.test),
        ("T18 Bridged skin", test_bridges.test),
        ("T19 Project settings", test_settings.test),
        ("T20 Command line end to end", test_cli.test),
        ("T21 Bad files and projects", test_checks.test),
        ("T22 Interface server", test_server.test),
    ]

    def _elegidas(args):
        if not args:
            return None
        nums = set()
        for a in args:
            ini, _, fin = a.upper().replace("T", "").partition("-")
            nums.update(range(int(ini), int(fin or ini) + 1))
        return nums

    import sys
    elegidas = _elegidas(sys.argv[1:])
    resultados = {}
    for nombre, prueba in pruebas:
        if elegidas is None or int(nombre.split()[0][1:]) in elegidas:
            try:        # una prueba que revienta cuenta como fallo y no corta el resto del banco
                resultados[nombre] = prueba()
            except Exception:
                import traceback
                traceback.print_exc()
                resultados[nombre] = False

    print("\n" + "#" * 70)
    print("#  OVERALL SUMMARY")
    print("#" * 70)
    todos = True
    for nombre, ok in resultados.items():
        print(f"   {'✅ PASS' if ok else '❌ FAIL'}   {nombre}")
        todos &= ok
    print("#" * 70)
    print(f"#  {'ALL GREEN ✅' if todos else 'FAILURES ❌'}")
    print("#" * 70)
    sys.exit(0 if todos else 1)
