"""
comprobaciones.py  —  Comprobaciones previas de un proyecto (antes de mallar)
============================================================================
Mallar y leer el material tarda minutos; un STL vacío, un G-code de otra pieza o un apoyo fuera de la
pieza tienen que saltar ANTES, en segundos y con un mensaje que diga qué hacer. Los mensajes son para
el usuario, en inglés. Dos niveles:

    errores  -> el análisis no puede salir bien: no se lanza
    avisos   -> se lanza, pero el usuario debe saberlo

comprobar(proyecto_validado, carpeta) -> (errores, avisos, info)
"""
import os
import re
import struct

import numpy as np

from gcode import clasificar_tipo

# Memoria de pico de resuelve.py (elementos cuadráticos, CG + GAMG, campos de resultados), medida con
# /usr/bin/time en un Apple M4: 58 195 tets -> 271 719 gdl, 1007 MB; 74 492 tets -> 346 692 gdl, 1223 MB.
# Pendiente ~2,9 kB/gdl y ~200 MB fijos. Se redondea hacia arriba: es para avisar, no para afinar.
BYTES_POR_GDL = 3000
BYTES_BASE = 250 * 1024 ** 2
GDL_POR_TET = {1: 3 * 0.20, 2: 4.67}   # P2: medido (271 719 / 58 195); P1: ~0,2 nodos por tet ×3
# Mallado + mapa de material (prepara_pieza): ajustado por mínimos cuadrados en un gancho, una
# escuadra, un colgador y una unión de robot (0,7 / 2,2 / 2,5 / 2,35 GB; error ±5 %). Manda el número
# de muestras del G-code (una cada 0,2 mm de trayectoria extruida) y las celdas de la rejilla de
# material (tope de 16 M en material.mapa_material). MARGEN_MALLA: que nunca se quede corta.
MALLA_BASE = 274 * 1024 ** 2
MALLA_POR_MUESTRA = 174
MALLA_POR_CELDA = 102
MARGEN_MALLA = 1.15
MAX_CELDAS_MATERIAL = 16_000_000


# ----------------------------------------------------------------------------- STL
def leer_stl(ruta):
    """Triángulos (N,3,3) de un STL binario o ASCII, y si era binario."""
    with open(ruta, "rb") as f:
        datos = f.read()
    if len(datos) >= 84:
        n = struct.unpack("<I", datos[80:84])[0]
        if len(datos) == 84 + 50 * n:
            reg = np.frombuffer(datos, dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]),
                                count=n, offset=84)
            return reg["v"].reshape(-1, 3, 3).astype(np.float64), True
    texto = datos.decode("ascii", errors="ignore")
    if not texto.lstrip().lower().startswith("solid"):
        raise ValueError("not an STL file (neither binary nor ASCII)")
    v = re.findall(r"vertex\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)", texto)
    if len(v) % 3:
        raise ValueError("the ASCII STL is truncated")
    return np.array(v, dtype=np.float64).reshape(-1, 3, 3), False


def _bordes_abiertos(tri):
    """Aristas que solo usa un triángulo (agujeros) en una superficie que debería ser cerrada."""
    p = np.round(tri.reshape(-1, 3), 5)
    _, idx = np.unique(p, axis=0, return_inverse=True)
    idx = idx.reshape(-1, 3)
    aristas = np.sort(np.concatenate([idx[:, [0, 1]], idx[:, [1, 2]], idx[:, [2, 0]]]), axis=1)
    _, cuenta = np.unique(aristas, axis=0, return_counts=True)
    return int((cuenta == 1).sum()), int((cuenta > 2).sum())


# ----------------------------------------------------------------------------- G-code
def escanear_gcode(ruta, max_lineas=20_000_000):
    """Una pasada rápida: lo que hace falta para avisar antes de leer el material en serio."""
    r = {"lineas": 0, "extrusiones": 0, "tipos": set(), "herramientas": set(), "pulgadas": False,
         "e_relativa": False, "min": np.full(3, np.inf), "max": np.full(3, -np.inf), "capas_z": set(),
         "arcos": 0, "puntos": [], "longitud_mm": 0.0}
    paso, cuenta = 1, 0
    num = re.compile(r"([XYZE])(-?\d*\.?\d+)")
    x = y = z = 0.0
    e_prev, rel_xyz = 0.0, False
    herramienta_activa = "T0"
    tipo = 0      # sin ;TYPE: todavía (inicio del G-code)
    with open(ruta, "r", errors="ignore") as f:
        for linea in f:
            r["lineas"] += 1
            if r["lineas"] > max_lineas:
                break
            s = linea.strip()
            if not s:
                continue
            if s[0] == ";":
                if s.startswith(";TYPE:") or s.startswith("; TYPE:"):
                    r["tipos"].add(s.split(":", 1)[1].strip().upper())
                    tipo = clasificar_tipo(s)
                continue
            cod = s.split(";", 1)[0].split()
            if not cod:
                continue
            c = cod[0].upper()
            if c == "G20":
                r["pulgadas"] = True
            elif c == "M83":
                r["e_relativa"] = True
            elif c == "M82":
                r["e_relativa"] = False
            elif c == "G91":
                rel_xyz = True
            elif c == "G90":
                rel_xyz = False
            elif re.fullmatch(r"T\d+", c):
                herramienta_activa = c
            elif c == "G92":
                for k, v in num.findall(s):
                    if k == "E":
                        e_prev = float(v)
            elif c in ("G0", "G1", "G2", "G3"):
                d = dict(num.findall(s.split(";", 1)[0]))
                x0, y0, z0 = x, y, z
                if rel_xyz:
                    x += float(d.get("X", 0)); y += float(d.get("Y", 0)); z += float(d.get("Z", 0))
                else:
                    x = float(d.get("X", x)); y = float(d.get("Y", y)); z = float(d.get("Z", z))
                if "E" in d:
                    e = float(d["E"])
                    de = e if r["e_relativa"] else e - e_prev
                    e_prev = e if not r["e_relativa"] else e_prev
                    if de > 1e-6 and c != "G0" and tipo > 0:      # solo la pieza: sin falda, brim, soportes
                        r["extrusiones"] += 1
                        r["longitud_mm"] += ((x - x0) ** 2 + (y - y0) ** 2 + (z - z0) ** 2) ** 0.5
                        r["herramientas"].add(herramienta_activa)
                        p = np.array([x, y, z])
                        r["min"] = np.minimum(r["min"], p)
                        r["max"] = np.maximum(r["max"], p)
                        cuenta += 1
                        if cuenta % paso == 0:            # muestra acotada: como mucho ~200 000 puntos
                            r["puntos"].append((x, y, z))
                            if len(r["puntos"]) >= 200_000:
                                r["puntos"] = r["puntos"][::2]
                                paso *= 2
                        r["capas_z"].add(round(z, 3))
                        if c in ("G2", "G3"):
                            r["arcos"] += 1
    return r


def _forma(puntos):
    """Descriptores de forma que no cambian al girar: (diámetro, volumen de la envolvente convexa,
    proporciones de sus ejes principales [1, b/a, c/a]). None si la nube es plana."""
    from scipy.spatial import ConvexHull, QhullError
    try:
        h = ConvexHull(puntos)
    except (QhullError, ValueError):
        return None
    if h.volume <= 0:
        return None
    v = puntos[h.vertices]
    muestra = v if len(v) <= 3000 else v[np.random.default_rng(0).choice(len(v), 3000, replace=False)]
    d = np.sqrt(((muestra[:, None, :] - muestra[None, :, :]) ** 2).sum(-1)).max()
    # Covarianza del SÓLIDO de la envolvente: suma de tetraedros (c0, cara), con c0 un punto interior
    c0 = v.mean(axis=0)
    seg, vol, prim = np.zeros((3, 3)), 0.0, np.zeros(3)
    for cara in h.simplices:
        a, b, c = puntos[cara] - c0
        vt = abs(np.dot(a, np.cross(b, c))) / 6.0
        sm = a + b + c
        seg += vt / 20.0 * (np.outer(a, a) + np.outer(b, b) + np.outer(c, c) + np.outer(sm, sm))
        prim += vt * sm / 4.0
        vol += vt
    cen = prim / vol
    ejes = np.sqrt(np.maximum(np.sort(np.linalg.eigvalsh(seg / vol - np.outer(cen, cen)))[::-1], 0.0))
    return float(d), float(h.volume), ejes / ejes[0]


# ----------------------------------------------------------------------------- memoria
def ram_total():
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


def estimar_memoria(n_tets, orden):
    gdl = n_tets * GDL_POR_TET.get(orden, GDL_POR_TET[2])
    return int(gdl), int(BYTES_BASE + BYTES_POR_GDL * gdl)


def estimar_memoria_malla(longitud_mm, dims_mm, altura_capa_mm, paso_mm=0.2, celda_mm=0.2):
    """Pico de memoria al mallar y leer el material del G-code (antes de resolver)."""
    muestras = longitud_mm / paso_mm
    L = np.asarray(dims_mm, float) + 2.0
    celdas = min(float(np.prod(L)) / (celda_mm * celda_mm * max(altura_capa_mm, 0.05)), MAX_CELDAS_MATERIAL)
    return int(MARGEN_MALLA * (MALLA_BASE + MALLA_POR_MUESTRA * muestras + MALLA_POR_CELDA * celdas))


# ----------------------------------------------------------------------------- todo junto
def _gb(n):
    return f"{n / 1024 ** 3:.1f} GB"


def _areas(tri):
    return 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)


def comprobar(p, carpeta, tets_previstos=None):
    from ajustes import NIVELES_MALLA, resolver
    errores, avisos, info = [], [], {}

    # --- STL
    ruta_stl = resolver(p["geometry"]["stl"], carpeta)
    try:
        tri, binario = leer_stl(ruta_stl)
    except (OSError, ValueError) as e:
        return [f"geometry.stl: cannot read {os.path.basename(ruta_stl)}: {e}"], avisos, info
    if len(tri) < 4:
        errores.append(f"geometry.stl: {os.path.basename(ruta_stl)} has {len(tri)} triangles; it is empty "
                       f"or not a solid")
    elif not np.isfinite(tri).all():
        errores.append("geometry.stl: the STL contains invalid coordinates (NaN or infinite)")
    else:
        dims_stl = tri.reshape(-1, 3).max(0) - tri.reshape(-1, 3).min(0)
        info["stl_triangulos"], info["stl_mm"] = len(tri), dims_stl
        abiertos, no_manifold = _bordes_abiertos(tri) if len(tri) < 2_000_000 else (0, 0)
        if abiertos or no_manifold:
            avisos.append(f"geometry.stl: the surface is not closed ({abiertos} open edges, {no_manifold} "
                          f"shared by more than two faces). LAMINAX repairs it, but check the mesh preview.")
        if dims_stl.max() < 1.0:
            avisos.append(f"geometry.stl: the part is only {dims_stl.max():.3f} units across. If the STL is "
                          f"in metres it is rescaled to the G-code automatically.")
    usa_caras = any(c["region"].get("type") == "faces"
                    for k in ("supports", "loads") for c in p["boundary_conditions"][k])
    if usa_caras and not binario:
        errores.append("boundary_conditions: 'faces' regions need a binary STL (this one is ASCII). "
                       "Re-export it as binary from your CAD or slicer.")
    if usa_caras and len(tri):
        for k in ("supports", "loads"):
            for i, c in enumerate(p["boundary_conditions"][k]):
                t = c["region"].get("triangles") or []
                if c["region"].get("type") == "faces" and t and max(t) >= len(tri):
                    errores.append(f"boundary_conditions.{k}[{i}]: triangle {max(t)} does not exist (the STL "
                                   f"has {len(tri)}); the STL changed after the faces were picked — pick them again")

    # --- G-code
    ruta_g = resolver(p["print"]["gcode"], carpeta)
    try:
        g = escanear_gcode(ruta_g)
    except OSError as e:
        errores.append(f"print.gcode: cannot read {os.path.basename(ruta_g)}: {e}")
        return errores, avisos, info
    if g["pulgadas"]:
        errores.append("print.gcode: the G-code uses inches (G20). Slice in millimetres.")
    if not g["tipos"]:
        errores.append("print.gcode: the G-code has no ';TYPE:' comments, so walls, skins and infill cannot be "
                       "told apart. Slice with Cura or an OrcaSlicer-family slicer, keeping their default "
                       "G-code comments.")
        return errores, avisos, info
    if g["extrusiones"] == 0:
        errores.append(f"print.gcode: {os.path.basename(ruta_g)} has no extrusion moves for the part (walls, "
                       f"skins or infill); it is not a sliced part, or it was cut short")
        return errores, avisos, info
    if len(g["herramientas"]) > 1:
        avisos.append(f"print.gcode: the part is printed with {len(g['herramientas'])} extruders "
                      f"({', '.join(sorted(g['herramientas']))}); all of them are analysed as the selected material.")
    info["gcode_extrusiones"], info["gcode_capas"] = g["extrusiones"], len(g["capas_z"])
    dims_g = g["max"] - g["min"]
    info["gcode_mm"] = dims_g
    zs = np.sort(np.fromiter(g["capas_z"], float))
    h_capa = float(np.median(np.diff(zs))) if len(zs) > 2 else 0.2
    info["memoria_malla"] = estimar_memoria_malla(g["longitud_mm"], dims_g, h_capa)
    if len(g["capas_z"]) < 3:
        avisos.append(f"print.gcode: only {len(g['capas_z'])} layers; is this the complete print?")

    # --- ¿Son la misma pieza? Medidas que no cambian al girar la pieza: el diámetro (mayor distancia
    # entre dos puntos) y el volumen de la envolvente convexa. A la misma pieza a otra escala k le
    # corresponden k y k³; la caja envolvente no sirve (un STL girado 114° cambia de proporciones).
    if "stl_mm" in info and len(g["puntos"]) >= 20 and dims_g.min() > 0:
        forma_stl = _forma(tri.reshape(-1, 3))
        forma_g = _forma(np.array(g["puntos"]))
        if forma_stl and forma_g:
            k = forma_g[0] / forma_stl[0]
            desajuste = (forma_g[1] / forma_stl[1]) ** (1 / 3) / k
            # proporciones de los ejes principales; el +0,05 absorbe que lo impreso son centros de cordón
            prop = np.max(np.abs(np.log((forma_g[2][1:] + 0.05) / (forma_stl[2][1:] + 0.05))))
            desajuste = max(desajuste, 1 / desajuste, float(np.exp(prop)))
            info["escala_stl"] = k
            s, gg = np.sort(info["stl_mm"])[::-1], np.sort(dims_g)[::-1]
            if desajuste > 1.2:
                errores.append(
                    "geometry/print: the STL and the G-code do not look like the same part "
                    f"(STL {s[0]:.1f} × {s[1]:.1f} × {s[2]:.1f} mm, printed {gg[0]:.1f} × {gg[1]:.1f} × {gg[2]:.1f} mm; "
                    f"their shapes differ by {100 * abs(desajuste - 1):.0f} % after scaling). Make sure the G-code "
                    "was sliced from this STL, with one part on the plate.")
            elif desajuste > 1.1:
                avisos.append(f"geometry/print: the STL and the printed part differ in shape by "
                              f"{100 * abs(desajuste - 1):.0f} %; supports, brims or a cut model can cause this. "
                              "Check the alignment in the results.")
            if abs(k - 1) > 0.02:
                avisos.append(f"geometry/print: the part was printed at {100 * k:.0f} % of the STL size; the STL "
                              "is rescaled to the printed size.")

    # --- Memoria
    m = p["mesh"]
    tets = tets_previstos or m["max_elements"] or NIVELES_MALLA[m["level"]][1]
    gdl, mem_solve = estimar_memoria(tets, m["element_order"])
    mem_malla = info.get("memoria_malla", 0)
    mem = max(mem_solve, mem_malla)        # el paso más caro: mallar (G-code grande) o resolver
    total = ram_total()
    info["gdl_max"], info["memoria_max"], info["memoria_solve"] = gdl, mem, mem_solve
    if total:
        paso = "reading the material from the G-code" if mem_malla > mem_solve else "the solve"
        remedio = ("The G-code is very long for this computer: analyse a smaller part or slice it with a "
                   "larger layer height." if mem_malla > mem_solve else
                   "Use a coarser mesh.level or lower mesh.max_elements.")
        if mem > 0.8 * total:
            errores.append(f"mesh: {paso} could need up to {_gb(mem)} of memory and the computer has "
                           f"{_gb(total)}. {remedio}")
        elif mem > 0.6 * total:
            avisos.append(f"mesh: {paso} could use up to {_gb(mem)} of the {_gb(total)} of memory; "
                          f"close other programs.")

    # --- Condiciones de contorno frente a la pieza
    if "stl_mm" in info:
        lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
        tol = 0.02 * (hi - lo).max()
        for k in ("supports", "loads"):
            for i, c in enumerate(p["boundary_conditions"][k]):
                r = c["region"]
                if r["type"] == "box":
                    a, b = np.array(r["min"]), np.array(r["max"])
                    if (a > b).any():
                        errores.append(f"boundary_conditions.{k}[{i}].region: min must be below max on every axis")
                    elif (b < lo - tol).any() or (a > hi + tol).any():
                        errores.append(f"boundary_conditions.{k}[{i}].region: the box does not touch the part "
                                       f"(part spans {np.round(lo, 1).tolist()} to {np.round(hi, 1).tolist()} mm "
                                       f"in STL coordinates)")
                elif r["type"] == "cylinder":
                    ax = "XYZ".index(r["axis"].upper())
                    otros = [j for j in range(3) if j != ax]
                    cen = np.array(r["center"])
                    if any(cen[j] + r["radius"] < lo[j] - tol or cen[j] - r["radius"] > hi[j] + tol for j in otros):
                        errores.append(f"boundary_conditions.{k}[{i}].region: the cylinder does not touch the part")
                elif r["type"] == "end":
                    # Un extremo de la caja envolvente puede ser una arista o un vértice de la pieza (STL
                    # girado): el motor cogería unas pocas facetas sueltas y el apoyo/carga sería un punto.
                    f = r["face"].upper()
                    e = "XYZ".index(f[0])
                    plano = lo[e] if f.endswith("MIN") else hi[e]
                    t_end = max(0.3, 0.01 * float(np.linalg.norm(hi - lo)))
                    cerca = np.abs(tri[:, :, e].mean(1) - plano) <= t_end
                    area = float(_areas(tri[cerca]).sum())
                    otros = [j for j in range(3) if j != e]
                    cara = float((hi - lo)[otros[0]] * (hi - lo)[otros[1]])
                    donde = f"boundary_conditions.{k}[{i}].region"
                    if area < 0.01 * cara:
                        errores.append(f"{donde}: the {r['face']} end of the part is an edge or a corner in the STL "
                                       f"(only {area:.1f} mm² of surface there), so it would act on a point. "
                                       f"Use picked faces, a box or a cylinder instead")
    return errores, avisos, info
