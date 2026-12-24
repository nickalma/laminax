"""
material.py
===========
MAPA DE MATERIAL desde el G-code: paredes / skin / infill / orientación (θ). Es el
idea central de LAMINAX: la pieza TAL COMO SE IMPRIMIÓ. Incluye la alineación robusta
STL↔G-code (con rotación).

mapa_material() reparte el volumen REALMENTE depositado sobre una rejilla fina y lo promedia
normalizando por el volumen de PIEZA dentro de la ventana, no por el de la ventana: así se
conserva la masa y el borde no se diluye. La resolución del material y la de la malla quedan
DESACOPLADAS (la malla converge; el material es un continuo a su escala física).
"""
import os

import numpy as np
from scipy.spatial import cKDTree

from gcode import read_gcode_path_dense, detectar_diametro_filamento


def _estimar_anchura_cordon(coords_g, vol, tipos, scan_res):
    """Anchura de cordón (extrusion width) y altura de capa DESDE el G-code.
    Es la escala física más fina con sentido para mallar: no tiene sentido pedir
    elementos más pequeños que el propio cordón impreso. Una pieza con boquilla 0.8
    tiene cordones ~2x más gruesos que una de 0.4 -> debe mallarse ~2x más basta.
    A = sección del cordón = Σvol_depositado / longitud_de_camino;  A = w·h_capa => w = A/h.
    Devuelve (w_mm, h_capa_mm) o (None, None) si no se puede estimar con fiabilidad."""
    es_mat = tipos > 0
    c = coords_g[es_mat]
    v = vol[es_mat]
    if len(c) < 10 or v.sum() <= 0:
        return None, None
    # Longitud de camino DEPOSITADO: tramos consecutivos cortos (los saltos largos son viajes)
    d = np.linalg.norm(np.diff(c, axis=0), axis=1)
    L = float(d[d < 3.0 * scan_res].sum())
    if L < 1e-6:
        return None, None
    A = float(v.sum()) / L                       # sección media del cordón (mm²)
    # Altura de capa: la diferencia de Z más frecuente entre capas, ponderada por material. En modo
    # jarrón la Z sube en continuo y la mediana de diferencias saldría casi nula.
    zs = np.unique(np.round(c[:, 2], 2))
    dz = np.diff(zs)
    dz = dz[dz > 0.04]
    h = float(np.median(dz)) if len(dz) else float(np.sqrt(A))
    h = float(np.clip(h, 0.05, 1.0))
    w = A / h
    # Cordura: una anchura de cordón realista está en ~[0.2, 2.0] mm
    if not (0.15 <= w <= 2.5):
        return None, None
    return float(w), float(h)


def _volumen_slicer_mm3(gcode_file, area_filamento):
    """Volumen de material que declara el slicer en los metadatos del G-code (mm³), para
    verificar la conservación de masa del parser. Soporta PrusaSlicer/Orca ('filament used
    [cm3]' o '[mm]') y Cura ('Filament used: X m'). None si no hay metadatos."""
    import re
    try:
        with open(gcode_file) as f:
            txt_ini = f.read(20000)
            f.seek(0, 2); tam = f.tell(); f.seek(max(0, tam - 20000))
            txt = txt_ini + f.read()
        m = re.search(r'filament used \[cm3\]\s*[:=]\s*([0-9.]+)', txt, re.I)
        if m:
            return float(m.group(1)) * 1000.0
        m = re.search(r'filament used \[mm\]\s*[:=]\s*([0-9.]+)', txt, re.I)
        if m:
            return float(m.group(1)) * area_filamento
        m = re.search(r'Filament used\s*[:=]\s*([0-9.]+)\s*m\b', txt, re.I)
        if m:
            return float(m.group(1)) * 1000.0 * area_filamento
    except Exception:
        pass
    return None


def campo_material_gcode(gcode_file, res_fondo=1.0, scan_res=0.2, filament_diameter_mm=None):
    """Lee el G-code: trayectoria por tipo, escala de impresión y orientación θ por celda.

    Devuelve un dict con:
      puntos_pieza: (N,5) x, y, z, tipo, volumen de lo depositado en la pieza
      s2, c2, ejes, shape: dirección de pared y piel en un grid de fondo a resolución fija
      theta_relleno      : ángulo de la celda de relleno (rad)
      part_min/part_max  : bbox de la PIEZA (solo material real, sin skirt) -> alinear
    """
    # Diámetro de filamento: del G-code si no se da (1.75 estándar vs 2.85 Ultimaker/BCN3D).
    if filament_diameter_mm is None:
        filament_diameter_mm = detectar_diametro_filamento(gcode_file)
        print(f"   Filament diameter: {filament_diameter_mm:.2f} mm (read from the G-code)")
    puntos = read_gcode_path_dense(gcode_file, resolution=scan_res, filament_diameter_mm=filament_diameter_mm,
                                   con_soportes=True)
    if puntos is None or len(puntos) == 0:
        raise ValueError("The G-code has no valid points.")
    # Los soportes no son la pieza, pero sostienen lo que se imprime encima: se guardan aparte para
    # no contar como puente la piel que apoya en ellos (mapa_material).
    soportes = puntos[puntos[:, 3] == -2]
    puntos = puntos[puntos[:, 3] != -2]
    if len(puntos) == 0:
        raise ValueError("The G-code has no valid points.")
    coords_g = puntos[:, :3]
    tipos = puntos[:, 3]
    vol = puntos[:, 4]

    # CONTROL DE CALIDAD — conservación de masa: el volumen que el parser reparte por la
    # pieza debe coincidir con el 'filament used' que declara el propio slicer. Si no
    # coincide, el mapa de material está mal (G-code exótico) y hay que pararse a mirar.
    vol_slicer = _volumen_slicer_mm3(gcode_file, 0.25 * np.pi * filament_diameter_mm**2)
    if vol_slicer:
        ratio = float(vol.sum()) / vol_slicer
        if abs(ratio - 1.0) > 0.05:
            print(f"   ⚠ MASS CONSERVATION: the reader captures {100*ratio:.1f}% of the material "
                  f"the slicer declares (should be ~100%). The material map may be wrong: "
                  f"check the G-code (unsupported commands?).")
        else:
            print(f"   ✓ Mass conservation: the reader captures {100*ratio:.1f}% of the slicer's material")

    # bbox de la PIEZA = solo material estructural (paredes/skin/infill), sin skirt (tipo 0)
    es_pieza = tipos > 0
    if not es_pieza.any():
        raise ValueError("The G-code has no recognisable ;TYPE: comments, so walls, skins and infill "
                         "cannot be told apart. Slice it with them turned on.")
    frac_sin_tipo = 1.0 - float(vol[es_pieza].sum()) / float(vol.sum())
    if frac_sin_tipo > 0.01:
        print(f"   ⚠ {100*frac_sin_tipo:.1f}% of the material has an unknown toolpath type "
              f"and is left out of the material map.")
    part_min = coords_g[es_pieza].min(axis=0)
    part_max = coords_g[es_pieza].max(axis=0)

    # Escala física del cordón impreso (para dimensionar la malla según el G-code)
    w_cordon, h_capa = _estimar_anchura_cordon(coords_g, vol, tipos, scan_res)

    # VARIAS PIEZAS EN LA CAMA: el G-code tendría material que no está en el STL y la alineación
    # casaría con un bbox que no es el de la pieza. Se detectan islas separadas en planta.
    _xy = coords_g[es_pieza][:, :2]
    _lo = _xy.min(axis=0)
    _ij = np.floor((_xy - _lo) / 1.0).astype(int)
    _ocup = np.zeros(_ij.max(axis=0) + 1, dtype=bool)
    _ocup[_ij[:, 0], _ij[:, 1]] = True
    import scipy.ndimage as _ndi
    _et, _n = _ndi.label(_ocup, structure=np.ones((3, 3), dtype=bool))
    if _n > 1:
        _masa = np.bincount(_et[_ij[:, 0], _ij[:, 1]], weights=vol[es_pieza])[1:]
        if np.sort(_masa)[-2] > 0.02 * _masa.sum():
            raise ValueError(f"The G-code has {_n} separate parts on the bed. LAMINAX analyses one part "
                             f"per G-code: slice only the part in the STL.")

    # Grid de fondo que cubre todo el toolpath (incluye skirt; no molesta al muestrear)
    min_c = coords_g.min(axis=0)
    max_c = coords_g.max(axis=0)
    min_x, min_y, min_z = min_c[0], min_c[1], 0.0
    max_x, max_y, max_z = max_c[0], max_c[1], max_c[2]
    nx = max(int(np.ceil((max_x - min_x) / res_fondo)), 1)
    ny = max(int(np.ceil((max_y - min_y) / res_fondo)), 1)
    nz = max(int(np.ceil((max_z - min_z) / res_fondo)), 1)
    dx = (max_x - min_x) / nx
    dy = (max_y - min_y) / ny
    dz = (max_z - min_z) / nz

    # Centros de celda
    cx = min_x + (np.arange(nx) + 0.5) * dx
    cy = min_y + (np.arange(ny) + 0.5) * dy
    cz = min_z + (np.arange(nz) + 0.5) * dz
    gx, gy, gz = np.meshgrid(cx, cy, cz, indexing="ij")
    centers = np.column_stack([gx.ravel(), gy.ravel(), gz.ravel()])
    N = len(centers)

    tree = cKDTree(centers)
    _, idx = tree.query(coords_g)

    # Dirección de los cordones de pared y piel (ángulo doble): la resultante se guarda sin
    # normalizar para que las celdas vacías no aporten ninguna dirección al interpolar.
    dxs = np.diff(coords_g[:, 0], prepend=coords_g[0, 0])
    dys = np.diff(coords_g[:, 1], prepend=coords_g[0, 1])
    theta_pts = np.arctan2(dys, dxs)
    solido = (tipos == 1) | (tipos == 2)
    s2 = np.bincount(idx[solido], weights=np.sin(2 * theta_pts[solido]), minlength=N)
    c2 = np.bincount(idx[solido], weights=np.cos(2 * theta_pts[solido]), minlength=N)
    # Momentos de ángulo cuádruple y número de muestras: con pieles alternas (+45/-45 capa a capa)
    # el doble ángulo se anula y no dice nada; el cuádruple distingue ±45 de 0/90. Ver capas_cordon.
    s4 = np.bincount(idx[solido], weights=np.sin(4 * theta_pts[solido]), minlength=N)
    c4 = np.bincount(idx[solido], weights=np.cos(4 * theta_pts[solido]), minlength=N)
    n_dir = np.bincount(idx[solido], minlength=N).astype(float)

    # Ángulo de la celda de relleno: Grid y líneas alternas son fuertes a lo largo de sus líneas y
    # muy blandos a 45°, y los slicers suelen laminarlos a ±45°. Ángulo cuádruple: 0° y 90° son lo mismo.
    tramo = np.hypot(dxs, dys) < 3.0 * scan_res
    inf = (tipos == 3) & tramo
    theta_relleno = (0.25 * float(np.arctan2(np.sin(4 * theta_pts[inf]).sum(),
                                             np.cos(4 * theta_pts[inf]).sum()))
                     if inf.any() else 0.0)

    # Nube de puntos de la PIEZA (sin skirt), submuestreada, para alinear con el STL
    pts_pieza = coords_g[es_pieza]
    if len(pts_pieza) > 40000:   # nube densa: el ICP de la alineación necesita target fino
        sel = np.random.default_rng(0).choice(len(pts_pieza), 40000, replace=False)
        pts_pieza = pts_pieza[sel]

    return {
        "puntos_pieza": puntos[es_pieza], "puntos_soporte": soportes,
        "s2": s2, "c2": c2, "s4": s4, "c4": c4, "n_dir": n_dir, "theta_relleno": theta_relleno,
        "part_min": part_min, "part_max": part_max,
        "part_points": pts_pieza,
        "ejes": (cx, cy, cz), "shape": (nx, ny, nz),   # para interpolar sobre la malla
        "w_cordon": w_cordon, "h_capa": h_capa,        # escala de impresión (para mallar)
    }


def capas_cordon(s2, c2, s4, c4, n):
    """Dos direcciones de cordón (θa, θb) que reproducen los momentos medidos en la celda.

    Pared y piel se modelan como un laminado de dos capas iguales a φ ± δ: <e^{2iθ}> = e^{2iφ}·cos 2δ.
    Una pared (todo en una dirección) da δ = 0; una piel alterna a ±45° da <e^{2iθ}> = 0, δ = 45° y
    φ sale del ángulo cuádruple, que vale -1 para ±45° y +1 para 0/90°. Antes se guardaba solo
    0,5·atan2(s2, c2): con pieles alternas eso es atan2(0, 0) = 0°, todo el cordón a lo largo de X.
    """
    n = np.maximum(n, 1e-12)
    m2c, m2s, m4c, m4s = c2 / n, s2 / n, c4 / n, s4 / n
    r2 = np.clip(np.hypot(m2c, m2s), 0.0, 1.0)
    delta = 0.5 * np.arccos(r2)
    phi2 = 0.5 * np.arctan2(m2s, m2c)
    # Con r2 pequeño la dirección del doble ángulo es ruido: φ sale del cuádruple,
    # <e^{4iθ}> = e^{4iφ}·cos 4δ con cos 4δ = 2·r2² - 1 (negativo para capas casi perpendiculares).
    signo = np.where(2 * r2 ** 2 - 1 < 0, -1.0, 1.0)
    phi4 = 0.25 * np.arctan2(signo * m4s, signo * m4c)
    phi = np.where(r2 > 0.3, phi2, phi4)
    vacio = n < 0.5
    phi = np.where(vacio, 0.0, phi)
    delta = np.where(vacio, 0.0, delta)
    return phi + delta, phi - delta


def _mascara_pieza(vertices, tets, cx, cy, cz):
    """Celdas de la rejilla dentro de la pieza: paridad de cruces de la frontera por columna Z.
    La frontera sale de la malla tetraédrica, no del STL: siempre es cerrada y es exactamente el
    dominio que se va a resolver (el STL puede venir con agujeros y auto-intersecciones)."""
    caras = np.vstack([tets[:, [0, 1, 2]], tets[:, [0, 1, 3]], tets[:, [0, 2, 3]], tets[:, [1, 2, 3]]])
    unicas, veces = np.unique(np.sort(caras, axis=1), axis=0, return_counts=True)
    frontera = vertices[unicas[veces == 1]]
    # Columnas ligeramente desplazadas: evita que caigan justo sobre una arista (doble cruce)
    dx, dy = cx[1] - cx[0], cy[1] - cy[0]
    px, py = cx + 0.0137 * dx, cy + 0.0071 * dy
    cambio = np.zeros((len(cx), len(cy), len(cz)), dtype=bool)
    for a, b, c in frontera:
        det = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(det) < 1e-12:
            continue                     # cara vertical: ninguna columna la cruza
        i0, i1 = np.searchsorted(px, [min(a[0], b[0], c[0]), max(a[0], b[0], c[0])])
        j0, j1 = np.searchsorted(py, [min(a[1], b[1], c[1]), max(a[1], b[1], c[1])])
        if i0 >= i1 or j0 >= j1:
            continue
        X, Y = np.meshgrid(px[i0:i1], py[j0:j1], indexing="ij")
        l1 = ((b[1] - c[1]) * (X - c[0]) + (c[0] - b[0]) * (Y - c[1])) / det
        l2 = ((c[1] - a[1]) * (X - c[0]) + (a[0] - c[0]) * (Y - c[1])) / det
        l3 = 1.0 - l1 - l2
        dentro = (l1 >= 0) & (l2 >= 0) & (l3 >= 0)
        if not dentro.any():
            continue
        z = l1[dentro] * a[2] + l2[dentro] * b[2] + l3[dentro] * c[2]
        k = np.searchsorted(cz, z)
        ok = k < len(cz)
        ii, jj = np.nonzero(dentro)
        cambio[ii[ok] + i0, jj[ok] + j0, k[ok]] ^= True
    return np.logical_xor.accumulate(cambio, axis=2)


def _anchura_relleno(puntos, h):
    """Anchura del cordón de relleno: volumen depositado / (longitud recorrida · altura de capa)."""
    p = puntos
    d = np.diff(p[:, :3], axis=0)
    paso = np.hypot(d[:, 0], d[:, 1])
    seguido = (p[:-1, 3] == 3) & (p[1:, 3] == 3) & (np.abs(d[:, 2]) < 1e-6) & (paso < 1.0)
    largo = float(paso[seguido].sum())
    if largo < 10.0:
        return None
    w = float(p[p[:, 3] == 3, 4].sum()) / (largo * h)
    return w if 0.15 <= w <= 2.5 else None


# Familias de líneas paralelas de cada celda: la separación entre líneas de una familia es
# familias · anchura / densidad (la fórmula de infill_line_distance de los slicers).
FAMILIAS_RELLENO = {"rectilinear": 1, "grid": 2}


# PUENTES. Un cordón de piel impreso sobre el aire (entre líneas de relleno ralo, o sobre un hueco)
# no se aplasta contra nada: queda redondo, cuelga y no suelda con sus vecinos. En una piel a ±45° la
# rigidez a lo largo de la pieza sale de esa unión lateral, así que la capa casi no trabaja.
# Ajustado con las vigas finas de [P19] (Porter et al. 2019: piel de 3 capas, relleno del 0 al 100 %)
# y comprobado con las gruesas (validation/bending_porter.py). Con «a» = media luz del puente (mm):
#   primera capa en puente : pierde L(a), de 0 con a <= a0 a 1 con a >= a1
#   capas de encima        : heredan la pérdida de la de abajo multiplicada por min(a / a_r, 0,6)
# En un hueco cerrado, «a» es la media luz del hueco; en un voladizo abierto al exterior, la distancia
# de cada punto al apoyo. El tope de 0,6 es el mayor valor que cubren los ensayos (puente de 24 mm):
# sin él, un voladizo largo arrastraría la pérdida a todas las capas de encima.
# La ley se cambia o se desactiva en el proyecto (print.bridge_skin, print.bridge_skin_law); la variable
# LAMINAX_BRIDGES="a0,a1,a_r" (o =0) sigue valiendo como atajo de desarrollo. Ver ajustes.avanzado().
PUENTE_A0_MM, PUENTE_A1_MM, PUENTE_AR_MM = 0.6, 1.3, 23.0


def _ley_puentes(config=None):
    from settings import avanzado
    v = avanzado(config, "bridge_skin_law")
    return tuple(float(x) for x in v) if v else None


def _perdida_por_puentes(ix, iy, capa, nx, ny, dx, ley, w, soporte=None):
    """Pérdida (0 = cordón bueno, 1 = no trabaja) de cada muestra depositada, por apoyo debajo.

    ix, iy: celda en planta de cada muestra  |  capa: índice de capa del G-code (0 = sobre la cama)
    soporte: (ix, iy, capa) de los soportes de impresión; apoyan, pero no son pieza
    Recorre las capas de abajo arriba. En cada una, lo que cae sobre material de la capa anterior
    hereda (atenuada) la pérdida de ese material; lo que cae sobre el aire es un puente, con la media
    luz «a» del hueco que salva: el máximo, dentro del hueco, de la distancia al apoyo más cercano.
    """
    import scipy.ndimage as ndi
    a0, a1, a_r = ley
    n_cierre = max(3, int(np.ceil(3.0 * w / dx)))
    perdida = np.zeros(len(ix), dtype=np.float32)
    orden = np.argsort(capa, kind="stable")
    cortes = np.flatnonzero(np.diff(capa[orden])) + 1
    grupos = np.split(orden, cortes)
    occ_ant = lam_ant = luz_ant = None
    sop_capa = {}
    if soporte is not None and len(soporte[0]):
        s_orden = np.argsort(soporte[2], kind="stable")
        s_cortes = np.flatnonzero(np.diff(soporte[2][s_orden])) + 1
        for sg in np.split(s_orden, s_cortes):
            m = np.zeros(nx * ny, dtype=bool)
            m[np.ravel_multi_index((soporte[0][sg], soporte[1][sg]), (nx, ny))] = True
            sop_capa[int(soporte[2][sg[0]])] = m.reshape(nx, ny)
    for g in grupos:
        k_capa = int(capa[g[0]])
        plano = np.ravel_multi_index((ix[g], iy[g]), (nx, ny))
        occ = np.zeros(nx * ny, dtype=bool)
        occ[plano] = True
        occ = occ.reshape(nx, ny)
        lam = np.zeros((nx, ny), dtype=np.float32)
        luz = np.zeros((nx, ny), dtype=np.float32)
        if occ_ant is not None:
            # un cordón apoya aunque pise medio cordón fuera del de abajo
            debajo = occ_ant | sop_capa[k_capa - 1] if (k_capa - 1) in sop_capa else occ_ant
            apoyo = ndi.binary_dilation(debajo, iterations=1)
            aire = occ & ~apoyo
            if aire.any():
                hueco = ~apoyo
                dist = ndi.distance_transform_edt(hueco) * dx
                etq, n = ndi.label(hueco)
                a_hueco = np.zeros(n + 1, dtype=np.float32)
                a_hueco[1:] = ndi.maximum(dist, etq, index=np.arange(1, n + 1))
                a = a_hueco[etq]
                # hueco abierto al exterior (voladizo): cuenta la distancia al apoyo, no la del hueco
                borde = np.unique(np.concatenate([etq[0], etq[-1], etq[:, 0], etq[:, -1]]))
                abierto = np.isin(etq, borde[borde > 0])
                a = np.where(abierto, dist, a)
                t = np.clip((a - a0) / max(a1 - a0, 1e-6), 0.0, 1.0)
                lam[aire] = (t * t * (3 - 2 * t))[aire]
                luz[aire] = a[aire]
                # Un apoyo estrecho (una línea de relleno) no salva al cordón: trabaja en serie con
                # los tramos en puente de cada lado, así que cuenta como ellos. Un apoyo ancho (pared,
                # zona maciza) sí: el cierre solo rellena los valles de menos de ~3 cordones.
                lam = np.where(occ, ndi.grey_closing(lam, size=n_cierre), 0.0).astype(np.float32)
                luz = np.where(occ, ndi.grey_closing(luz, size=n_cierre), 0.0).astype(np.float32)
            # sobre material: hereda la pérdida del material de debajo, atenuada según la luz
            sobre = occ & apoyo & (lam == 0)
            if lam_ant is not None and lam_ant.any():
                lam_d = ndi.grey_dilation(lam_ant, size=3)
                luz_d = ndi.grey_dilation(luz_ant, size=3)
                her = lam_d * np.clip(luz_d / a_r, 0.0, 0.6)
                lam[sobre] = her[sobre]
                luz[sobre] = luz_d[sobre]
        perdida[g] = lam.reshape(-1)[plano]
        occ_ant, lam_ant, luz_ant = occ, lam, luz
    return perdida


def mapa_material(puntos, vertices, tets, w, h, escala_homogenizacion_mm=3.0, res_mm=None,
                  max_celdas=16_000_000, celda_relleno=None, soportes=None, config=None):
    """Mapa de material de la pieza impresa, en el marco del G-code.

    puntos: (N,5) x, y, z, tipo, volumen  |  vertices, tets: malla ya en el marco del G-code
    w, h: anchura de cordón y altura de capa

    Devuelve (muestrear, info). muestrear(X) da, para puntos X, las fracciones de VOLUMEN LOCAL
    (vf_wall, vf_skin, vf_infill, vf_skin_util). vf_infill = fase de relleno × densidad de esa fase,
    de modo que la densidad de la fase se recupera como vf_infill / (1 - vf_wall - vf_skin).
    vf_skin_util es la piel que trabaja: vf_skin menos lo impreso en puente (ver _perdida_por_puentes).
    """
    import scipy.ndimage as ndi
    from scipy.interpolate import RegularGridInterpolator

    lo, hi = vertices.min(axis=0) - 1.0, vertices.max(axis=0) + 1.0
    L = hi - lo
    dx = res_mm if res_mm else 0.5 * w
    dz = h
    celdas = L[0] * L[1] * L[2] / (dx * dx * dz)
    if celdas > max_celdas:              # pieza grande: rejilla más gruesa para acotar la memoria
        f = (celdas / max_celdas) ** (1.0 / 3.0)
        dz = h * max(1, int(round(f)))
        dx = float(np.sqrt(L[0] * L[1] * L[2] / (max_celdas * dz)))
    # Rebanadas de la rejilla a múltiplos de dz desde la cama (z = 0): con capas de altura constante,
    # cada capa cae en su rebanada.
    lo[2] = np.floor(lo[2] / dz) * dz
    L = hi - lo
    nx, ny, nz = [max(3, int(np.ceil(L[i] / d))) for i, d in enumerate((dx, dx, dz))]
    cx = lo[0] + (np.arange(nx) + 0.5) * dx
    cy = lo[1] + (np.arange(ny) + 0.5) * dx
    cz = lo[2] + (np.arange(nz) + 0.5) * dz
    pieza = _mascara_pieza(vertices, tets, cx, cy, cz)
    vol_celda = dx * dx * dz
    vol_pieza = float(pieza.sum()) * vol_celda

    # Volumen depositado por tipo, barrido a lo ANCHO del cordón (perpendicular a la trayectoria):
    # binarlo en la línea central deja el medio cordón exterior fuera de su sitio y el borde sale
    # diluido. La Z del G-code es la parte alta del cordón.
    d = np.diff(puntos[:, :2], axis=0, append=puntos[-1:, :2])
    n = np.linalg.norm(d, axis=1, keepdims=True)
    perp = np.column_stack([-d[:, 1], d[:, 0]]) / np.maximum(n, 1e-9)
    desv = np.array([-1.0, 0.0, 1.0]) * w / 3.0
    # Memoria: con G-codes grandes hay millones de muestras ×3; índices en int32, tipo en int8 y
    # cada temporal se suelta en cuanto deja de hacer falta (un colgador de 4 M muestras pasaba de
    # 4 GB). Z y alturas de capa siguen en float64: deciden en qué rebanada cae cada capa.
    ix = np.concatenate([np.floor((puntos[:, 0] + o * perp[:, 0] - lo[0]) / dx) for o in desv]).astype(np.int32)
    iy = np.concatenate([np.floor((puntos[:, 1] + o * perp[:, 1] - lo[1]) / dx) for o in desv]).astype(np.int32)
    del d, n, perp
    tipo = np.tile(puntos[:, 3].astype(np.int8), 3)
    vol = np.tile(puntos[:, 4], 3) / 3.0
    # Capa del G-code de cada muestra y su altura REAL (la Z es la parte alta del cordón). Con capa
    # adaptativa o primera capa más alta, la altura media no vale: una capa de 0,30 mm metida en una
    # rebanada de 0,20 la desborda y deja vacía la de al lado (una esfera maciza se leía con bandas
    # al 80 %). En modo jarrón la Z sube de forma continua y no hay capas: se usa la altura media.
    z_capas, capa_p = np.unique(np.round(puntos[:, 2], 3), return_inverse=True)
    h_capas = np.diff(z_capas, prepend=0.0)
    if z_capas[0] > 3.0 * h:                       # la pieza no empieza en la cama
        h_capas[0] = h
    if np.median(h_capas) < 0.25 * h:              # Z continua (jarrón, no planar)
        h_capas[:] = h
    h_capas = np.clip(h_capas, 0.02, 4.0 * h)
    capa = np.tile(capa_p.astype(np.int32), 3)
    zt = np.tile(puntos[:, 2], 3)
    hc = h_capas[capa]
    ok = (ix >= 0) & (ix < nx) & (iy >= 0) & (iy < ny)
    ix, iy, tipo, vol, capa, zt, hc = ix[ok], iy[ok], tipo[ok], vol[ok], capa[ok], zt[ok], hc[ok]
    del ok
    ley = _ley_puentes(config)
    sop = None
    if ley and soportes is not None and len(soportes):
        # soportes en la rejilla, con la capa de la pieza que tienen a su misma altura
        sx = np.floor((soportes[:, 0] - lo[0]) / dx).astype(int)
        sy = np.floor((soportes[:, 1] - lo[1]) / dx).astype(int)
        sc = np.clip(np.searchsorted(z_capas, np.round(soportes[:, 2], 3)), 0, len(z_capas) - 1)
        m = ((sx >= 0) & (sx < nx) & (sy >= 0) & (sy < ny)
             & (np.abs(z_capas[sc] - soportes[:, 2]) < 0.5 * h))
        sop = (sx[m], sy[m], sc[m])
    perdida = (_perdida_por_puentes(ix, iy, capa, nx, ny, dx, ley, w, sop) if ley
               else np.zeros(len(ix), np.float32))
    # Cada muestra se reparte entre las rebanadas que ocupa su capa, en proporción al solape.
    zb = zt - hc
    k0 = np.floor((zb - lo[2]) / dz + 1e-6).astype(np.int32)
    k1 = np.floor((zt - lo[2]) / dz - 1e-6).astype(np.int32)
    trozos = []
    for j in range(int((k1 - k0).max()) + 1):
        k = k0 + j
        solape = np.minimum(zt, lo[2] + (k + 1) * dz) - np.maximum(zb, lo[2] + k * dz)
        m = (k <= k1) & (k >= 0) & (k < nz) & (solape > 1e-9)
        trozos.append((ix[m], iy[m], k[m], tipo[m], vol[m] * solape[m] / hc[m], perdida[m]))
    del capa
    ix, iy, iz, tipo, vol, perdida = (None,) * 6        # suelta los originales antes de juntar los trozos
    ix, iy, iz, tipo, vol, perdida = [np.concatenate(c) for c in zip(*trozos)]
    del trozos, zt, zb, hc, k0, k1, solape, m

    def _depositado(t, peso=None):
        m = tipo == t
        return (np.bincount(np.ravel_multi_index((ix[m], iy[m], iz[m]), (nx, ny, nz)),
                            weights=vol[m] if peso is None else vol[m] * peso[m], minlength=nx * ny * nz)
                .reshape(nx, ny, nz).astype(np.float32) / vol_celda)

    def _media(campo, norma, Lxy, Lz, pasadas=1):
        tam = (max(3, int(round(Lxy / dx))),) * 2 + (max(3, int(round(Lz / dz))),)
        num, den = campo, norma.astype(np.float32)
        for _ in range(pasadas):
            num = ndi.uniform_filter(num, tam, mode="constant")
            den = ndi.uniform_filter(den, tam, mode="constant")
        return num / np.maximum(den, 1e-6), den

    # Pared y piel: ventana del orden del cordón, normalizada por la PIEZA (sin dilución en el borde)
    L_xy, L_z = max(2.5 * w, 3 * dx), 3 * dz
    phi_w = np.clip(_media(_depositado(1), pieza, L_xy, L_z)[0], 0.0, 1.0)
    phi_s = np.minimum(np.clip(_media(_depositado(2), pieza, L_xy, L_z)[0], 0.0, 1.0), 1.0 - phi_w)
    phi_c = 1.0 - phi_w - phi_s
    # Piel que trabaja: la misma media, descontando lo impreso en puente. La geometría (phi_s) no
    # cambia: el hueco que deja la piel mala no lo ocupa el relleno.
    piel_mala = np.clip(_media(_depositado(2, perdida), pieza, L_xy, L_z)[0], 0.0, 1.0)
    phi_s_util = np.clip(phi_s - piel_mala, 0.0, 1.0)
    _m2 = tipo == 2
    frac_puente = float((vol[_m2] * perdida[_m2]).sum()) / max(float(vol[_m2].sum()), 1e-12)

    # Relleno: densidad de la FASE = volumen de relleno / volumen de la fase, en una ventana mayor
    # que su celda repetitiva, que crece al bajar la densidad (separación de líneas ~ w/rho).
    v_inf = _depositado(3)
    # La fase del relleno se mide con la ventana de pared y piel en el plano pero capa a capa en Z:
    # con la ventana de tres capas, la piel invadía las capas de relleno vecinas y contaba como hueco
    # capas que son piel maciza. En un núcleo delgado (probeta de 4 mm, 1,6 mm de relleno) eso bajaba
    # la densidad leída del 100 % al 91 %. Sin ventana en el plano, el borde de la pared cuenta como
    # hueco y sale peor (79 %).
    tam = (max(3, int(round(L_xy / dx))),) * 2 + (1,)
    _den = ndi.uniform_filter(pieza.astype(np.float32), tam, mode="constant")
    _sol = sum(ndi.uniform_filter(_depositado(t), tam, mode="constant") for t in (1, 2))
    fase = np.clip(1.0 - _sol / np.maximum(_den, 1e-6), 0.0, 1.0) * pieza
    rho_global = min(float(v_inf.sum()) / max(float(fase.sum()), 1e-9), 1.0)
    # Ventana = la separación entre líneas de una familia (el periodo del patrón), con el cordón del
    # propio relleno, en tres pasadas (casi gaussiana). Una caja de un periodo anula el rizado de la
    # celda; más corta, lo deja pasar. Antes era 1,8·w/rho con la anchura media de TODOS los cordones:
    # en Triangles (3·w/rho) quedaba a 0,4 periodos y un relleno uniforme del 20 % se leía entre el 10 %
    # y el 46 % según el punto. Esa densidad falsa movía la rigidez local y, sobre todo, el FoS del
    # relleno, que es un mínimo: siempre encontraba el punto más denso.
    w_relleno = _anchura_relleno(puntos, h) or w
    periodo = FAMILIAS_RELLENO.get(celda_relleno, 3) * w_relleno / max(rho_global, 0.02)
    caja = min(25.0, max(0.6 * escala_homogenizacion_mm, periodo, 3 * dx))
    L_rho = caja
    rho, den = _media(v_inf, fase, caja, caja, pasadas=3)
    rho = np.clip(np.where(den > 1e-3, rho, rho_global), 0.0, 1.0)
    region = pieza & (phi_c > 0.5)

    ejes = (cx, cy, cz)
    interp = [RegularGridInterpolator(ejes, c, bounds_error=False, fill_value=None)
              for c in (phi_w, phi_s, phi_c * rho, phi_s_util)]

    def muestrear(X):
        return tuple(np.clip(f(X), 0.0, 1.0) for f in interp)

    info = {
        "part_density": float(vol.sum()) / max(vol_pieza, 1e-9),
        "infill_density": float(np.median(rho[region])) if region.any() else float("nan"),
        "vol_pieza_mm3": vol_pieza, "res_mm": dx, "ventana_relleno_mm": L_rho,
        "piel_en_puente": frac_puente,
    }
    return muestrear, info


def _rotaciones_ortogonales():
    """Las 24 rotaciones propias del grupo octaédrico (permutaciones de ejes con
    signos, det = +1). Cubren todas las colocaciones realistas de un slicer:
    traslación, giros de 90°/180°/270° y tumbar la pieza sobre cualquier cara."""
    import itertools
    rots = []
    for p in itertools.permutations(range(3)):
        for sg in itertools.product((1, -1), repeat=3):
            M = np.zeros((3, 3))
            for i, j in enumerate(p):
                M[i, j] = sg[i]
            if round(float(np.linalg.det(M))) == 1:
                rots.append(M)
    return rots


def _pulir_icp(R, t, src, tree, gcode_pts, n=30):
    """Pulido ICP corto desde una inicialización YA buena (bbox). Lleva al sub-mm."""
    P = (R @ src.T).T + t
    prev = np.inf
    for _ in range(n):
        dd, idx = tree.query(P)
        B = gcode_pts[idx]
        ca, cb = P.mean(axis=0), B.mean(axis=0)
        U, _, Vt = np.linalg.svd((P - ca).T @ (B - cb))
        Rr = Vt.T @ U.T
        if np.linalg.det(Rr) < 0:
            Vt[-1] *= -1.0
            Rr = Vt.T @ U.T
        tr = cb - Rr @ ca
        P = (Rr @ P.T).T + tr
        R, t = Rr @ R, Rr @ t + tr
        m = float(dd.mean())
        if prev - m < 1e-4:
            break
        prev = m
    return R, t, float(tree.query((R @ src.T).T + t)[0].mean())


def _apoyar_en_cama(R, t, stl_pts, g_min, primera_capa_max=0.6):
    """La cara inferior de la pieza está en la cama (z = 0) si la primera capa se imprimió ahí.

    Los puntos del G-code son el EJE de los cordones: la primera capa va a z = h0 (0,2 mm) aunque el
    material empiece en 0. Encajar la superficie del STL con esos ejes dejaba la pieza desplazada en
    vertical una fracción de capa, distinta en cada laminado; en una barra de 4 mm a flexión eso es
    medio milímetro de piel donde más trabaja. Con balsa (primera capa alta) no se toca."""
    if g_min[2] > primera_capa_max:
        return R, t
    z = (R @ np.asarray(stl_pts, float).T)[2] + t[2]
    t = t.copy()
    t[2] -= float(z.min())
    return R, t


def alinear_stl_a_gcode(stl_pts, gcode_pts, override_R=None):
    """Lleva el marco del STL al del G-code: gcode ≈ R @ stl + t.

    MÉTODO POR CAJA ENVOLVENTE (robusto). Un slicer no gira la pieza de forma
    arbitraria: la coloca en la cama con una orientación ORTOGONAL (traslación + a lo
    sumo giros de 90°/180° o tumbada sobre una cara). Por eso:
      1) Probamos las 24 orientaciones ortogonales y nos quedamos con aquellas cuyas
         DIMENSIONES de bbox coinciden con las del material del G-code.
      2) Alineamos por el CENTRO del bbox (no por centroide: el centro del bbox NO se
         sesga con la densidad de puntos, que es lo que despistaba al método antiguo).
      3) Entre las que cuadran, elegimos la de mayor solape real y la pulimos con ICP.
    Si NINGUNA orientación cuadra el bbox -> la pieza no coincide (otra geometría,
    escalada, o girada de forma no ortogonal): se usa registro PCA+ICP como último
    recurso y el error alto resultante hará saltar el aviso.

    override_R: matriz 3x3 de rotación impuesta por el usuario (escape manual).
    Devuelve (R, t, dist_media_mm, ambiguo).
    """
    stl_pts = np.asarray(stl_pts, float)
    gcode_pts = np.asarray(gcode_pts, float)
    s_min, s_max = stl_pts.min(0), stl_pts.max(0)
    g_min, g_max = gcode_pts.min(0), gcode_pts.max(0)
    s_dim, g_dim = s_max - s_min, g_max - g_min
    s_ctr, g_ctr = (s_min + s_max) / 2, (g_min + g_max) / 2
    tree = cKDTree(gcode_pts)

    rng = np.random.default_rng(0)
    src = stl_pts if len(stl_pts) <= 20000 else stl_pts[rng.choice(len(stl_pts), 20000, replace=False)]

    def _score(R, t):
        return float(tree.query((R @ src.T).T + t)[0].mean())

    # --- Override manual --------------------------------------------------------
    if override_R is not None:
        R = np.asarray(override_R, float)
        t = g_ctr - R @ s_ctr
        R, t, d = _pulir_icp(R, t, src, tree, gcode_pts)
        R, t = _apoyar_en_cama(R, t, stl_pts, g_min)
        return R, t, _score(R, t), False

    # --- Método por bbox --------------------------------------------------------
    tol_dim = np.maximum(0.03 * g_dim, 2.0)     # 3% de la dimensión o 2 mm
    candidatos = []
    for R in _rotaciones_ortogonales():
        if np.all(np.abs(np.abs(R) @ s_dim - g_dim) <= tol_dim):   # ¿cuadra el bbox?
            t = g_ctr - R @ s_ctr
            candidatos.append((_score(R, t), R, t))

    if candidatos:
        candidatos.sort(key=lambda c: c[0])
        d0 = candidatos[0][0]
        # ambigüedad real: otra orientación DISTINTA solapa casi igual de bien
        tol = max(0.5, 0.3 * d0)
        empatados = [c for c in candidatos if c[0] <= d0 + tol]
        ambiguo = len(empatados) > 1
        # Entre las que encajan igual (pieza simétrica), la más parecida a como viene el STL: la
        # traza mayor. Antes se cogía cualquiera y una barra podía quedar boca abajo, con la primera
        # capa arriba.
        _, R, t = max(empatados, key=lambda c: (round(float(np.trace(c[1])), 6), -c[0]))
        R, t, d = _pulir_icp(R, t, src, tree, gcode_pts)
        R, t = _apoyar_en_cama(R, t, stl_pts, g_min)
        return R, t, _score(R, t), ambiguo

    # --- Fallback: registro PCA + ICP (giro no ortogonal o pieza distinta) -------
    cs, cd = stl_pts.mean(0), gcode_pts.mean(0)
    _, Vs = np.linalg.eigh((stl_pts - cs).T @ (stl_pts - cs))
    _, Vd = np.linalg.eigh((gcode_pts - cd).T @ (gcode_pts - cd))
    import itertools
    sols = []
    for sg in itertools.product((1, -1), repeat=3):
        R0 = Vd @ (Vs * np.array(sg)).T
        if np.linalg.det(R0) < 0:
            continue
        sols.append(_pulir_icp(R0, cd - R0 @ cs, src, tree, gcode_pts, n=60))
    R, t, d = min(sols, key=lambda s: s[2])
    return R, t, d, False


if __name__ == "__main__":
    import sys
    g = sys.argv[1] if len(sys.argv) > 1 else "GCODES/viga20grid.gcode"
    campo = campo_material_gcode(g, res_fondo=1.0)
    print(f"part bounding box (no skirt): {campo['part_min'].round(2)} -> {campo['part_max'].round(2)}")
    print(f"bead w={campo['w_cordon']}, layer h={campo['h_capa']}")
    tp, v = campo["puntos_pieza"][:, 3], campo["puntos_pieza"][:, 4]
    for nombre, t in (("wall", 1), ("skin", 2), ("infill", 3)):
        print(f"  {nombre:8s} {v[tp == t].sum():10.1f} mm3")
