"""
paths.py  —  Dónde escribe LAMINAX
==================================
Todo lo que LAMINAX genera al trabajar (mallas, caché de casos, resultados, la caché de compilación de
FEniCSx) va a UNA carpeta, `.work/` dentro del repositorio, o a la que diga LAMINAX_WORKDIR.
Así nada queda repartido por el ordenador. `python laminax.py clean` borra lo regenerable (cachés y
resultados sueltos); `clean --all` también los proyectos guardados aquí.

Importar este módulo ANTES que dolfinx: fija XDG_CACHE_HOME para que la compilación JIT (FFCx) no
escriba en ~/.cache.
"""
import os
import shutil
import sys
import traceback

MOTOR = os.path.dirname(os.path.abspath(__file__))
TRABAJO = os.path.abspath(os.path.expanduser(os.environ.get("LAMINAX_WORKDIR") or os.path.join(MOTOR, ".work")))
CASOS = os.path.join(TRABAJO, "cases")            # malla + material preparados, uno por huella
RESULTADOS = os.path.join(TRABAJO, "results")      # salidas de las herramientas sueltas
PROYECTOS = os.path.join(TRABAJO, "projects")      # una carpeta por proyecto *.laminax.json
JIT = os.path.join(TRABAJO, "jit")                  # caché de compilación de FEniCSx

MARCA = os.path.join(TRABAJO, ".laminax-workdir")   # limpiar_todo solo borra carpetas con esta marca

os.makedirs(TRABAJO, exist_ok=True)
if not os.path.exists(MARCA) and not os.listdir(TRABAJO):   # solo se marca una carpeta nueva o vacía
    with open(MARCA, "w") as _f:
        _f.write("LAMINAX work folder. Safe to delete; `python laminax.py clean` does it.\n")
os.environ.setdefault("XDG_CACHE_HOME", JIT)
os.environ.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")   # choque de OpenMP en Mac (pymeshlab + VTK)
# LAMINAX corre en una sola máquina: sin esto Open MPI puede elegir UCX sobre la tarjeta de red y abortar.
os.environ.setdefault("OMPI_MCA_pml", "ob1")
os.environ.setdefault("OMPI_MCA_btl", "self,vader")


def resultados(*partes):
    """Ruta dentro de results/, creando la carpeta."""
    p = os.path.join(RESULTADOS, *partes)
    os.makedirs(os.path.dirname(p) if os.path.splitext(p)[1] else p, exist_ok=True)
    return p


def tamano(carpeta):
    total = 0
    for raiz, _, ficheros in os.walk(carpeta):
        for f in ficheros:
            try:
                total += os.path.getsize(os.path.join(raiz, f))
            except OSError:
                pass
    return total


def limpiar(todo=False):
    """Borra lo regenerable (casos preparados, resultados sueltos, caché JIT). Con todo=True, también los
    proyectos y casos de la interfaz. Devuelve los bytes liberados."""
    if not os.path.isfile(MARCA):   # nunca borrar dentro de una carpeta que no creó LAMINAX
        raise RuntimeError(f"{TRABAJO} is not a LAMINAX work folder (no {os.path.basename(MARCA)}); "
                           f"nothing deleted")
    n = 0
    for d in (CASOS, RESULTADOS, JIT) + ((PROYECTOS,) if todo else ()):
        if os.path.isdir(d):
            n += tamano(d)
            shutil.rmtree(d, ignore_errors=True)
    return n


# ----------------------------------------------------------------------------- errores sin traceback
REGISTRO_ERROR = os.path.join(TRABAJO, "last_error.log")
ISSUES = "https://github.com/nickalma/laminax/issues"


def _excepthook(tipo, valor, tb):
    """Un error inesperado no debe enseñar un traceback al usuario: mensaje corto y el detalle a un
    fichero que puede adjuntar al informar del fallo. LAMINAX_DEBUG=1 enseña el traceback."""
    if issubclass(tipo, KeyboardInterrupt):
        print("\nStopped.", file=sys.stderr)
        return
    detalle = "".join(traceback.format_exception(tipo, valor, tb))
    if os.environ.get("LAMINAX_DEBUG"):
        sys.stderr.write(detalle)
        return
    try:
        with open(REGISTRO_ERROR, "w", encoding="utf-8") as f:
            f.write(f"{' '.join(sys.argv)}\n\n{detalle}")
        donde = f"Details saved to {REGISTRO_ERROR}"
    except OSError:
        donde = "Run again with LAMINAX_DEBUG=1 for details"
    print(f"\n✗ LAMINAX stopped in {os.path.basename(sys.argv[0])}: {tipo.__name__}: {valor}\n"
          f"  {donde}.\n"
          f"  If the input files are fine, this is a bug: please report it at {ISSUES} with that file.",
          file=sys.stderr)


sys.excepthook = _excepthook
