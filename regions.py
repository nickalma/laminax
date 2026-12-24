"""
regions.py  —  Apoyos y cargas definidos sobre triángulos del STL
==================================================================
La interfaz guarda lo que se pincha como índices de triángulos del STL, pero el motor calcula sobre
una malla remallada. Cada faceta de frontera de la malla busca el triángulo del STL más cercano y
pertenece a la región si ese triángulo está elegido y su normal coincide. Una caja, en cambio, solo
coge las facetas enteramente dentro, y en una cara con chaflanes perdía hasta la mitad del área.
"""
import struct

import numpy as np


def leer_stl_binario(ruta):
    """Triángulos (N,3,3) y normales (N,3) en el orden EXACTO del fichero. pyvista funde puntos y
    quita degenerados, lo que descolocaría los índices: por eso no se usa aquí."""
    with open(ruta, "rb") as f:
        datos = f.read()
    n = struct.unpack("<I", datos[80:84])[0]
    if len(datos) != 84 + 50 * n:
        raise ValueError(f"{ruta} is not a valid binary STL.")
    reg = np.frombuffer(datos, dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]), count=n, offset=84)
    tri = reg["v"].reshape(-1, 3, 3).astype(np.float64)
    nrm = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    largo = np.linalg.norm(nrm, axis=1, keepdims=True)
    return tri, nrm / np.maximum(largo, 1e-30)


def area_triangulos(tri):
    return 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)


class MarcoSTL:
    """Pasa de la malla al marco del STL, deshaciendo la orientación y la escala de prepara_pieza."""

    def __init__(self, datos_cache):
        f = datos_cache.files
        self.escala = float(datos_cache["stl_scale"]) if "stl_scale" in f else 1.0
        self.ctr = datos_cache["scale_center"] if "scale_center" in f else np.zeros(3)
        self.R = datos_cache["R_orientation"] if "R_orientation" in f else np.eye(3)
        self.c = datos_cache["orientation_center"] if "orientation_center" in f else np.zeros(3)

    def a_dict(self):
        """Para guardarlo en el reporte: el informe no debe depender de lo que haya en CACHE/."""
        return {"stl_scale": self.escala, "scale_center": np.asarray(self.ctr).tolist(),
                "R_orientation": np.asarray(self.R).tolist(), "orientation_center": np.asarray(self.c).tolist()}

    @classmethod
    def desde_dict(cls, d):
        class _Datos(dict):
            files = d
        return cls(_Datos({k: np.asarray(v, float) for k, v in d.items()}))

    def puntos(self, X):
        Y = (self.R.T @ (X - self.c).T).T + self.c
        return self.ctr + (Y - self.ctr) / self.escala

    def direcciones(self, N):
        return (self.R.T @ N.T).T


def en_region(triangulos, ruta_stl, marco, puntos, normales):
    """Máscara de las facetas (punto medio y normal saliente, en el marco de la malla) que pertenecen
    a la región formada por `triangulos`."""
    import pyvista as pv
    tri, nrm = leer_stl_binario(ruta_stl)
    caras = np.hstack([np.full((len(tri), 1), 3), np.arange(3 * len(tri)).reshape(-1, 3)])
    sup = pv.PolyData(tri.reshape(-1, 3), caras.ravel())
    ids = sup.find_closest_cell(marco.puntos(puntos))
    elegido = np.zeros(len(tri), dtype=bool)
    elegido[np.asarray(triangulos, dtype=int)] = True
    coincide = np.einsum("ij,ij->i", nrm[ids], marco.direcciones(normales)) > 0.5
    return elegido[ids] & coincide
