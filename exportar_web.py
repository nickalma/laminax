"""
exportar_web.py  —  Malla y campos para el visor de la interfaz
===============================================================
Escribe un binario compacto que lee interfaz/static/visor.js: puntos en el marco del STL (el mismo
que ve el usuario al elegir apoyos y cargas), tetraedros, caras exteriores ya orientadas hacia fuera
y los campos por punto o por elemento. Lleva los tetraedros, no solo la piel, para que el visor
pueda cortar la pieza y enseñar el interior.

Formato: b"LMXW", uint32 con la longitud de la cabecera JSON, la cabecera (rellena a múltiplo de 4)
y los bloques de datos en little-endian, cada uno en el offset que indica la cabecera.
"""
import json
import struct

import numpy as np

MAGIA = b"LMXW"


def caras_exteriores(tets):
    """Caras que pertenecen a un solo tetraedro, orientadas hacia fuera, y su tetraedro."""
    tets = np.asarray(tets, np.int64)
    # Cara i = la opuesta al vértice i; con este orden la normal apunta hacia el vértice opuesto
    # en un tetraedro positivo, así que luego se comprueba y se da la vuelta donde haga falta.
    loc = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    caras = tets[:, loc].reshape(-1, 3)
    duenio = np.repeat(np.arange(len(tets)), 4)
    opuesto = tets[:, [0, 1, 2, 3]].reshape(-1)
    clave = np.sort(caras, axis=1)
    _, inv, cuenta = np.unique(clave, axis=0, return_inverse=True, return_counts=True)
    unica = cuenta[inv.ravel()] == 1
    return caras[unica], duenio[unica], opuesto[unica]


def vecinos_tets(tets):
    """Tetraedro al otro lado de cada cara (cara i = la opuesta al vértice i); 0xFFFFFFFF en la piel."""
    tets = np.asarray(tets, np.int64)
    loc = np.array([[1, 2, 3], [0, 3, 2], [0, 1, 3], [0, 2, 1]])
    clave = np.sort(tets[:, loc].reshape(-1, 3), axis=1)
    _, inv = np.unique(clave, axis=0, return_inverse=True)
    inv = inv.ravel()
    orden = np.argsort(inv, kind="stable")
    par = np.nonzero(inv[orden][1:] == inv[orden][:-1])[0]
    a, b = orden[par], orden[par + 1]
    v = np.full(4 * len(tets), 0xFFFFFFFF, np.uint64)
    v[a], v[b] = b // 4, a // 4
    return v


def orientar_fuera(puntos, caras, opuesto):
    a, b, c = (puntos[caras[:, k]] for k in range(3))
    n = np.cross(b - a, c - a)
    dentro = np.einsum("ij,ij->i", n, puntos[opuesto] - a) > 0
    caras = caras.copy()
    caras[dentro] = caras[dentro][:, [0, 2, 1]]
    return caras


def calidad_tets(puntos, tets):
    """6·√2·V / l_rms³: 1 en el tetraedro regular, 0 en uno aplastado."""
    p = puntos[tets]
    v = np.abs(np.einsum("ij,ij->i", p[:, 1] - p[:, 0], np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))) / 6
    aristas = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]
    l2 = sum(np.sum((p[:, i] - p[:, j]) ** 2, axis=1) for i, j in aristas) / 6
    return 6 * np.sqrt(2) * v / np.maximum(l2, 1e-30) ** 1.5


def escribir(ruta, puntos, tets, campos, meta=None):
    """campos: lista de dicts {id, nombre, grupo, unidad, donde: "punto"|"celda", datos}.
    Los datos vectoriales van como (n, 3) y los escalares como (n,)."""
    puntos = np.asarray(puntos, np.float64)
    tets = np.asarray(tets, np.int64)
    caras, duenio, opuesto = caras_exteriores(tets)
    caras = orientar_fuera(puntos, caras, opuesto)

    bloques, cab_campos = [], []

    def bloque(nombre, arr, tipo):
        arr = np.ascontiguousarray(arr, dtype="<f4" if tipo == "f32" else "<u4")
        bloques.append((nombre, tipo, arr))

    bloque("puntos", puntos, "f32")
    bloque("tets", tets, "u32")
    bloque("caras", caras, "u32")
    bloque("cara_tet", duenio, "u32")
    bloque("vecinos", vecinos_tets(tets), "u32")
    for c in campos:
        d = np.asarray(c["datos"], np.float64)
        n_esperado = len(puntos) if c["donde"] == "punto" else len(tets)
        if d.shape[0] != n_esperado:
            raise ValueError(f"El campo {c['id']} tiene {d.shape[0]} valores y se esperaban {n_esperado}.")
        comp = 1 if d.ndim == 1 else d.shape[1]
        fin = np.isfinite(d)
        d = np.where(fin, d, 0.0)
        bloque(f"campo:{c['id']}", d, "f32")
        cab_campos.append({k: c[k] for k in ("id", "nombre", "grupo", "unidad", "donde")}
                          | {"comp": comp, "min": float(d.min()), "max": float(d.max())}
                          | ({"categorias": c["categorias"]} if "categorias" in c else {}))

    cab = {"n_puntos": len(puntos), "n_tets": len(tets), "n_caras": len(caras),
           "campos": cab_campos, "meta": meta or {}, "bloques": []}
    # Dos pasadas: la longitud de la cabecera fija dónde empiezan los datos.
    for _ in range(2):
        texto = json.dumps(cab, ensure_ascii=False).encode()
        texto += b" " * (-len(texto) % 4)
        offset = 8 + len(texto)
        cab["bloques"] = []
        for nombre, tipo, arr in bloques:
            cab["bloques"].append({"nombre": nombre, "tipo": tipo, "offset": offset, "n": int(arr.size)})
            offset += arr.nbytes
    texto = json.dumps(cab, ensure_ascii=False).encode()
    texto += b" " * (-len(texto) % 4)
    with open(ruta, "wb") as f:
        f.write(MAGIA + struct.pack("<I", len(texto)) + texto)
        for _, _, arr in bloques:
            f.write(arr.tobytes())
    return cab


def leer_cabecera(ruta):
    with open(ruta, "rb") as f:
        if f.read(4) != MAGIA:
            raise ValueError("No es un fichero del visor de LAMINAX.")
        n = struct.unpack("<I", f.read(4))[0]
        return json.loads(f.read(n))


def leer(ruta):
    """Para las pruebas: devuelve (cabecera, {nombre de bloque: array})."""
    with open(ruta, "rb") as f:
        datos = f.read()
    if datos[:4] != MAGIA:
        raise ValueError("No es un fichero del visor de LAMINAX.")
    n = struct.unpack("<I", datos[4:8])[0]
    cab = json.loads(datos[8:8 + n])
    arrs = {b["nombre"]: np.frombuffer(datos, "<f4" if b["tipo"] == "f32" else "<u4", b["n"], b["offset"])
            for b in cab["bloques"]}
    return cab, arrs


def campos_material(vf_wall, vf_skin, vf_infill, theta_rad):
    """Lo que el motor leyó del G-code, por elemento."""
    fr = np.stack([vf_wall, vf_skin, vf_infill], axis=1)
    fase = np.where(fr.sum(axis=1) < 0.02, 3, np.argmax(fr, axis=1))
    return [
        {"id": "fase", "nombre": "Fase dominante", "grupo": "Material leído", "unidad": "", "donde": "celda",
         "datos": fase, "categorias": ["Pared", "Piel", "Relleno", "Hueco"]},
        {"id": "vf_pared", "nombre": "Fracción de pared", "grupo": "Material leído", "unidad": "", "donde": "celda", "datos": vf_wall},
        {"id": "vf_piel", "nombre": "Fracción de piel", "grupo": "Material leído", "unidad": "", "donde": "celda", "datos": vf_skin},
        {"id": "vf_relleno", "nombre": "Fracción de relleno", "grupo": "Material leído", "unidad": "", "donde": "celda", "datos": vf_infill},
        {"id": "material_total", "nombre": "Material depositado", "grupo": "Material leído", "unidad": "",
         "donde": "celda", "datos": fr.sum(axis=1)},
        {"id": "theta", "nombre": "Dirección del cordón", "grupo": "Material leído", "unidad": "°", "donde": "celda",
         "datos": np.degrees(theta_rad)},
    ]
