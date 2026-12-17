"""
relleno.py  —  Leyes de relleno por patrón (MATERIALES/celdas_relleno.json, ver homogeneizar.py)
================================================================================================
Interpola, para la densidad de cada elemento, la rigidez y la resistencia de la celda repetitiva.
A densidad 1 el resultado es exactamente el macizo. Módulos relativos al sólido; resistencias
relativas a la del sólido en tracción (a densidad 1, el cortante vale 1/√3: Von Mises).
"""
import json
import os
import re

import numpy as np

_AQUI = os.path.dirname(os.path.abspath(__file__))
RUTA_CELDAS = os.path.join(_AQUI, "MATERIALES", "celdas_relleno.json")

# Nombres de los slicers -> celda calculada. exacto=False: se usa la celda más parecida y se avisa.
_NOMBRES = {
    "grid": ("grid", True), "triangles": ("triangles", True), "honeycomb": ("honeycomb", True),
    "gyroid": ("gyroid", True), "cubic": ("cubic", True), "rectilinear": ("rectilinear", True),
    "crosshatch": ("rectilinear", False), "line": ("rectilinear", True), "lines": ("rectilinear", True),
    "zigzag": ("rectilinear", True), "alignedrectilinear": ("rectilinear", False),
    "adaptivecubic": ("cubic", False), "supportcubic": ("cubic", False), "quartercubic": ("cubic", False),
    "cubicsubdiv": ("cubic", False), "tetrahedral": ("cubic", False), "octet": ("cubic", False),
    "trihexagon": ("triangles", False), "stars": ("triangles", False),
    "3dhoneycomb": ("honeycomb", False), "concentric": ("rectilinear", False),
    "lightning": ("rectilinear", False), "hilbertcurve": ("rectilinear", False),
}


def normalizar_patron(nombre):
    """Devuelve (celda, exacto), o (None, False) si el nombre no se reconoce."""
    clave = re.sub(r"[^a-z0-9]", "", str(nombre).lower())
    return _NOMBRES.get(clave, (None, False))


def detectar_patron(ruta_gcode):
    """Patrón de relleno declarado en el G-code (Orca/Bambu, Prusa, ajustes de Cura) o None."""
    # El prefijo descarta top_fill_pattern, bottom_fill_pattern, etc., que son de las pieles.
    pat = re.compile(r"(?<![a-z_])(?:sparse_infill_pattern|fill_pattern|infill_pattern)\s*=\s*([A-Za-z0-9_\-]+)")
    with open(ruta_gcode, "r", errors="ignore") as f:
        inicio = f.read(200_000)
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 200_000))
        final = f.read()
    m = pat.search(inicio) or pat.search(final)
    if m:
        return m.group(1)
    # La app de Cura guarda los ajustes cambiados al final, en líneas ";SETTING_3 " de 80 caracteres
    # que parten la cadena por cualquier sitio, con los saltos de línea escritos como "\n" literal.
    cura = "".join(l[len(";SETTING_3 "):] for l in final.splitlines() if l.startswith(";SETTING_3 "))
    m = pat.search(cura.replace("\\\\n", "\n").replace("\\n", "\n"))
    return m.group(1) if m else None


def _tabla(celda):
    with open(RUTA_CELDAS) as f:
        return json.load(f)["patrones"][celda]["tabla"]


def _interp(rho, nodos_rho, nodos_valor):
    """Interpolación log-log; por debajo de la tabla sigue la pendiente de los dos primeros nodos."""
    x = np.log(np.asarray(nodos_rho))
    y = np.log(np.asarray(nodos_valor))
    r = np.log(np.clip(rho, 1e-4, 1.0))
    v = np.interp(r, x, y)
    pendiente = (y[1] - y[0]) / (x[1] - x[0])
    return np.exp(np.where(r < x[0], y[0] + pendiente * (r - x[0]), v))


def factores(celda, rho, rho_macizo=1.0):
    """Para densidades rho (array): dict con módulos E_xy, E_z, G_z, G_xy y resistencias S_*.
    rho_macizo: densidad que el lector ve en lo impreso macizo (ver densidad_macizo). Es el estado
    al que corresponden los datos del material, así que ahí la celda vale exactamente el macizo."""
    t = _tabla(celda)
    rho_macizo = float(np.clip(rho_macizo, t[-1]["rho"] + 0.05, 1.0))
    r = [f["rho"] for f in t] + [rho_macizo]
    rho = np.minimum(np.asarray(rho, dtype=float), rho_macizo)
    salida = {}
    for clave, campo, tope in (("E_xy", "E_xy", 1.0), ("E_z", "E_z", 1.0),
                               ("G_z", "shear", 1.0), ("G_xy", "shear_xy", 1.0)):
        salida[clave] = _interp(rho, r, [f[campo] for f in t] + [tope])
    for clave, modo, tope in (("S_xy", "xy", 1.0), ("S_z", "z", 1.0),
                              ("S_sh", "shear", 1.0 / np.sqrt(3.0)), ("S_sxy", "shear_xy", 1.0 / np.sqrt(3.0))):
        salida[clave] = _interp(rho, r, [f["resistencia"][modo] for f in t] + [tope])
    return salida


def densidad_macizo(vf_wall, vf_skin, vf_infill, minimo=50):
    """Densidad que el lector asigna a lo impreso macizo en ESTE G-code: mediana del material en las
    celdas donde manda la pared o la piel. Con Cura (flujo de piel e interior macizo al 95 %) sale
    ~0,92-0,95; con flujo 100 %, ~0,98. Los datos del material vienen de probetas impresas macizas, así
    que esa lectura es la que equivale al 100 %: sin esto, el relleno al 100 % de Cura se trataba como
    poroso (celda al 92 %: un 18 % menos rígido y un 34 % menos resistente a cortante que las pieles,
    que son las mismas líneas)."""
    tot = np.asarray(vf_wall) + np.asarray(vf_skin) + np.asarray(vf_infill)
    sol = np.asarray(vf_wall) + np.asarray(vf_skin)
    m = (tot > 0.5) & (sol >= 0.9 * tot)
    if m.sum() < minimo:
        return 1.0
    return float(np.clip(np.median(tot[m]), 0.85, 1.0))


def clasificar_patron(puntos):
    """Deduce el patrón de relleno de las trayectorias cuando el G-code no lo declara.

    puntos: (N,5) x, y, z, tipo, volumen, en el orden de impresión. Mira, capa a capa, en cuántas
    direcciones van las líneas de relleno y si se desplazan al subir:
      curvas (sin direcciones dominantes) -> gyroid
      1 dirección por capa                -> rectilinear (líneas alternas, zigzag, crosshatch)
      2 direcciones, iguales en cada capa -> grid;  que se desplazan con Z -> cubic (tetraédrico)
      3 direcciones con tramos cortos     -> honeycomb
      3 direcciones, iguales en cada capa -> triangles; que se desplazan con Z -> cubic
    Devuelve (celda, datos) o (None, datos) si no hay relleno suficiente para decidir.
    """
    p = np.asarray(puntos)
    d = np.diff(p[:, :3], axis=0)
    paso = np.hypot(d[:, 0], d[:, 1])
    ok = (p[:-1, 3] == 3) & (p[1:, 3] == 3) & (np.abs(d[:, 2]) < 1e-6) & (paso > 1e-6) & (paso < 1.0)
    if ok.sum() < 200:
        return None, {"motivo": "poco relleno"}
    ang = np.mod(np.arctan2(d[ok, 1], d[ok, 0]), np.pi)
    largo = paso[ok]
    capa = np.round(p[:-1][ok, 2], 2)
    xy = p[:-1][ok, :2]
    bins = 36
    picos_capa, concentracion, run_rel, dominante = [], [], [], {}
    for z in np.unique(capa):
        m = capa == z
        if largo[m].sum() < 5.0:
            continue
        h = np.bincount((ang[m] / np.pi * bins).astype(int) % bins, weights=largo[m], minlength=bins)
        h = (np.roll(h, 1) + 2 * h + np.roll(h, -1)) / 4.0
        tot = h.sum()
        picos = [i for i in range(bins) if h[i] >= h[i - 1] and h[i] > h[(i + 1) % bins] and h[i] > 0.08 * tot]
        if not picos:
            continue
        picos_capa.append(len(picos))
        concentracion.append(sum(h[[(i + k) % bins for i in picos for k in (-1, 0, 1)]]) / tot)
        dominante[z] = (np.pi * (max(picos, key=lambda i: h[i]) + 0.5) / bins, xy[m])
        # Tramos rectos: pasos consecutivos sin cambio de dirección
        a = ang[m]
        corte = np.r_[True, np.abs(np.angle(np.exp(2j * (a[1:] - a[:-1])))) > np.deg2rad(6)]
        grupos = np.cumsum(corte)
        tramo = np.bincount(grupos, weights=largo[m])[1:]
        ext = float(np.linalg.norm(np.ptp(xy[m], axis=0)))
        run_rel.append(float(np.average(tramo, weights=tramo)) / max(ext, 1e-9))
    if len(picos_capa) < 4:
        return None, {"motivo": "pocas capas de relleno"}
    datos = {"concentracion": float(np.median(concentracion)), "direcciones": int(np.median(picos_capa)),
             "tramo_relativo": float(np.median(run_rel))}
    if datos["concentracion"] < 0.55:
        return "gyroid", datos

    # ¿Se desplazan las líneas al subir? Correlación del perfil perpendicular entre capas separadas
    # 1, 2 y 3 mm. Medido: grid, triangles y tri-hexagon repiten el perfil exacto (1.00); cubic y
    # adaptive cubic bajan a 0.2-0.65.
    zs = sorted(dominante)
    corr = []
    for i, z in enumerate(zs):
        for sep in (1.0, 2.0, 3.0):
            j = next((k for k in range(i + 1, len(zs)) if zs[k] - z >= sep - 0.05), None)
            if j is None:
                continue
            t1, q1 = dominante[z]
            t2, q2 = dominante[zs[j]]
            if abs(np.angle(np.exp(2j * (t1 - t2)))) > np.deg2rad(8):
                continue                      # otra dirección: no comparable
            n = np.array([-np.sin(t1), np.cos(t1)])
            lo = min((q1 @ n).min(), (q2 @ n).min())
            hi = max((q1 @ n).max(), (q2 @ n).max())
            nb = max(int((hi - lo) / 0.1), 10)
            h1, _ = np.histogram(q1 @ n, bins=nb, range=(lo, hi))
            h2, _ = np.histogram(q2 @ n, bins=nb, range=(lo, hi))
            if h1.std() > 0 and h2.std() > 0:
                corr.append(float(np.corrcoef(h1, h2)[0, 1]))
    datos["correlacion_entre_capas"] = float(np.median(corr)) if corr else None
    se_desplaza = bool(corr) and datos["correlacion_entre_capas"] < 0.9
    k = datos["direcciones"]
    if k <= 1:
        return "rectilinear", datos
    # Honeycomb: zigzag de tramos cortos (medido 0.04 del tamaño de la capa, frente a ~0.6)
    if datos["tramo_relativo"] < 0.15:
        return "honeycomb", datos
    if k == 2:
        return ("cubic" if se_desplaza else "grid"), datos
    return ("cubic" if se_desplaza else "triangles"), datos
