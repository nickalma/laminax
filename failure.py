"""
failure.py  —  Factor de seguridad de la pieza a partir del campo por elemento
============================================================================
El mínimo de un elemento no sirve: junto a un apoyo idealizado la tensión es singular y crece
sin límite al refinar. Un percentil del volumen tampoco: depende del tamaño de la pieza (añadir
volumen sin carga sube el FoS) y esconde concentradores reales.

Aquí se usa la idea de la distancia crítica: el material no rompe por el valor en un punto, sino
por el estado en un entorno de tamaño físico. Se promedia el índice de fallo (1/FoS) en una esfera
de radio fijo, ligado al cordón impreso: el resultado no depende del resto de la pieza. La zona
pegada a un apoyo ideal se aparta y se informa por separado.
"""
import numpy as np
from scipy.spatial import cKDTree


def promedio_en_radio(valores, vol, centros, radio):
    """Media ponderada por volumen de `valores` en una esfera alrededor de cada elemento."""
    arbol = cKDTree(centros)
    pares = arbol.sparse_distance_matrix(arbol, radio, output_type="coo_matrix")
    distinto = pares.row != pares.col       # el propio elemento se añade abajo (distancia 0)
    i, j = pares.row[distinto], pares.col[distinto]
    num = valores * vol + np.bincount(i, weights=valores[j] * vol[j], minlength=len(vol))
    den = vol + np.bincount(i, weights=vol[j], minlength=len(vol))
    return num / den


def fos_de_pieza(fos, vol, centros, radio_critico, cerca_de_apoyo):
    """FoS de la pieza. fos, vol, centros: por elemento. cerca_de_apoyo: máscara de la zona apartada.

    Devuelve un dict con el FoS de la pieza y su elemento, el peor valor puntual fuera de los
    apoyos y el FoS en la zona de los apoyos (None si no hay elementos ahí).
    """
    indice = 1.0 / np.maximum(fos, 1e-9)
    fos_medio = 1.0 / np.maximum(promedio_en_radio(indice, vol, centros, radio_critico), 1e-9)
    fuera = np.where(~cerca_de_apoyo)[0]
    if len(fuera) == 0:                     # pieza más pequeña que la zona: no se puede apartar
        fuera = np.arange(len(fos))
    idx = int(fuera[np.argmin(fos_medio[fuera])])
    idx_pico = int(fuera[np.argmin(fos[fuera])])
    apoyo = float(fos_medio[cerca_de_apoyo].min()) if cerca_de_apoyo.any() else None
    return {"fos": float(fos_medio[idx]), "idx": idx, "fos_pico": float(fos[idx_pico]),
            "idx_pico": idx_pico, "fos_apoyo": apoyo}
