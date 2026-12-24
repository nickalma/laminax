"""
case_cache.py  —  Caché de malla y material, una carpeta por caso
=================================================================
Cada caso se prepara en CACHE/<huella>/. La huella identifica el caso por el CONTENIDO del STL y
del G-code y por los parámetros de malla, así que dos casos (la interfaz y la línea de comandos a
la vez, o la regresión mientras se trabaja) nunca se pisan, y un STL o G-code cambiado no puede
reutilizar una caché vieja. Con un único CACHE/ compartido, resolver un config después de preparar
otro devolvía en silencio la malla y el material de la otra pieza.
"""
import hashlib
import json
import os
import shutil
import time

from paths import CASOS as RAIZ, MOTOR, tamano

MAX_CASOS = 20      # cachés guardadas; las menos usadas se borran (se regeneran en segundos)
MAX_BYTES = 2 * 1024 ** 3   # y nunca más de 2 GB entre todas (LAMINAX_CACHE_GB lo cambia)


def _sha_fichero(ruta):
    h = hashlib.sha256()
    # Las rutas de los configs son relativas a Motor/: no depender de desde dónde se llame.
    with open(os.path.join(MOTOR, os.path.expanduser(ruta)), "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


VERSION_MATERIAL = 8     # 2-4: piel en puente; 5: cada capa repartida según su altura real; 7: guarda la fracción en puente;
                         # 8: nombres en inglés


def huella_caso(config):
    """Huella del caso: mismo STL + mismo G-code + mismos parámetros de malla."""
    from settings import avanzado
    par = {**config.get("mesh", {}), **config.get("mesh_stl", {})}
    partes = {
        "stl": _sha_fichero(config["files"]["input_stl"]),
        "gcode": _sha_fichero(config["files"]["input_gcode"]),
        "mesh": par,
        # Lo que cambia el mapa de material sin cambiar los ficheros: la versión del lector y la
        # ley de puentes. Sin esto, una caché preparada con el lector anterior se daba por buena.
        "material": [VERSION_MATERIAL, avanzado(config, "bridge_skin_law")],
    }
    return hashlib.sha256(json.dumps(partes, sort_keys=True).encode()).hexdigest()


def dir_cache(config, crear=False):
    """Carpeta de caché de este caso."""
    d = os.path.join(RAIZ, huella_caso(config)[:16])
    if crear:
        os.makedirs(d, exist_ok=True)
    return d


def ruta(config, nombre):
    """Ruta de un fichero de la caché de este caso, p. ej. ruta(config, "material_fields.npz")."""
    return os.path.join(dir_cache(config), nombre)


def limpiar(conservar=None):
    """Borra las cachés menos usadas por encima de MAX_CASOS (nunca la que se está usando)."""
    if not os.path.isdir(RAIZ):
        return
    dirs = [os.path.join(RAIZ, n) for n in os.listdir(RAIZ) if os.path.isdir(os.path.join(RAIZ, n))]
    dirs.sort(key=os.path.getmtime, reverse=True)
    tope = float(os.environ.get("LAMINAX_CACHE_GB", 0) or 0) * 1024 ** 3 or MAX_BYTES
    acumulado = 0
    for i, d in enumerate(dirs):
        n = tamano(d)
        acumulado += n
        if i < MAX_CASOS and acumulado <= tope:
            continue
        if conservar and os.path.abspath(d) == os.path.abspath(conservar):
            continue
        shutil.rmtree(d, ignore_errors=True)
        acumulado -= n


def tocar(d):
    """Marca la caché como usada ahora (para la limpieza por antigüedad)."""
    try:
        os.utime(d, (time.time(), time.time()))
    except OSError:
        pass
