"""
rutas.py  —  Dónde escribe LAMINAX
==================================
Todo lo que LAMINAX genera al trabajar (mallas, caché de casos, resultados, la caché de compilación de
FEniCSx) va a UNA carpeta, `.trabajo/` dentro del repositorio, o a la que diga LAMINAX_WORKDIR.
Así nada queda repartido por el ordenador. `python laminax.py clean` borra lo regenerable (cachés y
resultados sueltos); `clean --all` también los proyectos guardados aquí.

Importar este módulo ANTES que dolfinx: fija XDG_CACHE_HOME para que la compilación JIT (FFCx) no
escriba en ~/.cache.
"""
import os
import shutil

MOTOR = os.path.dirname(os.path.abspath(__file__))
TRABAJO = os.path.abspath(os.path.expanduser(os.environ.get("LAMINAX_WORKDIR") or os.path.join(MOTOR, ".trabajo")))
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
