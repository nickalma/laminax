"""
Runner del banco de VERIFICACIÓN de LAMINAX.
Ejecuta todos los tests analíticos (independientes de calibración) y resume.

Uso:
  python verificacion/run_all.py            # todo (más de media hora)
  python verificacion/run_all.py T1-T9      # solo un tramo
  python verificacion/run_all.py T10-T13 T2
"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import rutas  # noqa: F401,E402  (carpeta de trabajo y caché JIT antes que dolfinx)
import test_motor
import test_rotacion
import test_termico
import test_avanzado
import test_kirsch
import test_material
import test_fallo
import test_relleno
import test_regiones
import test_lector
import test_visor
import test_capas
import test_malla
import test_calibracion
import test_puentes
import test_ajustes
import test_cli
import test_comprobaciones
import test_servidor

if __name__ == "__main__":
    print("\n" + "#" * 70)
    print("#  BANCO DE VERIFICACIÓN LAMINAX  —  motor vs soluciones analíticas")
    print("#" * 70)

    pruebas = [
        ("T1 Tracción (exactitud)", test_motor.test_traccion),
        ("T2 Cantilever (locking)", test_motor.test_cantilever),
        ("T3 Rotación C16/C26/C36", test_rotacion.test),
        ("T4 Termoelasticidad", test_termico.test),
        ("T5 Solución manufacturada (MMS ortótropo)", test_avanzado.test_mms),
        ("T6 Fuera de eje (acoplamiento)", test_avanzado.test_offaxis),
        ("T7 Placa con agujero (Kirsch Kt≈3)", test_kirsch.test_kirsch),
        ("T8 Mapa de material y ley de rigidez", test_material.test_t8),
        ("T9 G-code -> desplazamiento", test_material.test_t9),
        ("T10 Factor de seguridad de la pieza", test_fallo.test),
        ("T11 Leyes de relleno calculadas", test_relleno.test),
        ("T12 Regiones elegidas sobre el STL", test_regiones.test),
        ("T13 Lector de G-code frente al slicer", test_lector.test),
        ("T14 Formato del visor de la interfaz", test_visor.test),
        ("T15 Pieles alternas como laminado de dos capas", test_capas.test),
        ("T16 La malla de volumen reproduce el STL", test_malla.test),
        ("T17 Calibración inversa de las resistencias", test_calibracion.test),
        ("T18 Piel impresa en puente", test_puentes.test),
        ("T19 Ajustes del proyecto", test_ajustes.test),
        ("T20 Línea de comandos de principio a fin", test_cli.test),
        ("T21 Comprobaciones previas y errores sin traceback", test_comprobaciones.test),
        ("T22 Servidor de la interfaz", test_servidor.test),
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
