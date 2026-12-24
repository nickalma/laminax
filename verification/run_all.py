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
    print("#  BANCO DE VERIFICACIÓN LAMINAX  —  motor vs soluciones analíticas")
    print("#" * 70)

    pruebas = [
        ("T1 Tracción (exactitud)", test_engine.test_traccion),
        ("T2 Cantilever (locking)", test_engine.test_cantilever),
        ("T3 Rotación C16/C26/C36", test_rotation.test),
        ("T4 Termoelasticidad", test_thermal.test),
        ("T5 Solución manufacturada (MMS ortótropo)", test_advanced.test_mms),
        ("T6 Fuera de eje (acoplamiento)", test_advanced.test_offaxis),
        ("T7 Placa con agujero (Kirsch Kt≈3)", test_kirsch.test_kirsch),
        ("T8 Mapa de material y ley de rigidez", test_material.test_t8),
        ("T9 G-code -> desplazamiento", test_material.test_t9),
        ("T10 Factor de seguridad de la pieza", test_failure.test),
        ("T11 Leyes de relleno calculadas", test_infill.test),
        ("T12 Regiones elegidas sobre el STL", test_regions.test),
        ("T13 Lector de G-code frente al slicer", test_reader.test),
        ("T14 Formato del visor de la interfaz", test_viewer.test),
        ("T15 Pieles alternas como laminado de dos capas", test_layers.test),
        ("T16 La malla de volumen reproduce el STL", test_mesh.test),
        ("T17 Calibración inversa de las resistencias", test_calibration.test),
        ("T18 Piel impresa en puente", test_bridges.test),
        ("T19 Ajustes del proyecto", test_settings.test),
        ("T20 Línea de comandos de principio a fin", test_cli.test),
        ("T21 Comprobaciones previas y errores sin traceback", test_checks.test),
        ("T22 Servidor de la interfaz", test_server.test),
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
    print("#  RESUMEN GLOBAL")
    print("#" * 70)
    todos = True
    for nombre, ok in resultados.items():
        print(f"   {'✅ PASA' if ok else '❌ FALLA'}   {nombre}")
        todos &= ok
    print("#" * 70)
    print(f"#  {'TODO VERDE ✅' if todos else 'HAY FALLOS ❌'}")
    print("#" * 70)
    sys.exit(0 if todos else 1)
