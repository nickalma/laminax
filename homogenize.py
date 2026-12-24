"""
homogenize.py  —  Leyes de relleno calculadas, sin ensayos
============================================================
Rigidez y resistencia de cada patrón de relleno a partir de su celda repetitiva. La geometría es
periódica y adimensional (la homogeneización no depende de la escala), definida por un campo cuya
isolínea fija la densidad. Se resuelve la celda con un método FFT (Galerkin, operador de Green en
el esquema rotado de Willot, gradiente conjugado), hueco = 1e-4 del sólido, sólido isótropo E=1.

Salida (materials/infill_cells.json), para cada patrón y en los ejes de la celda:
  módulos relativos al sólido: E_xy, E_z, shear (G_xz, G_yz), shear_xy (G_xy)
  resistencia macroscópica relativa a la del sólido en cada modo (p99 de Von Mises en el sólido)
La anisotropía del propio plástico la aporta materials/<material>.json.

Uso (solo hace falta al cambiar la geometría o añadir un patrón; varios minutos):
  python homogenize.py --out materials/infill_cells.json
"""
import argparse
import json
import os

import numpy as np

NU = 0.35
DENSIDADES = (0.1, 0.2, 0.4, 0.7)


def _rejilla(L, N):
    return np.meshgrid(*[(np.arange(n) + 0.5) * l / n for l, n in zip(L, N)], indexing="ij")


def _plano(u):
    """Distancia (en periodos) al plano medio más cercano de una familia periódica."""
    return np.abs(u - np.floor(u) - 0.5)


# Cordón de referencia para las celdas que dependen de la escala: anchura w y altura de capa h.
W_CORDON, H_CAPA = 0.4, 0.2


def _campo(patron, N3=64, N2=128, rho=None):
    """Devuelve (campo, L): el sólido son las celdas con campo < isolínea."""
    if patron == "grid":                  # líneas X e Y en cada capa: prisma
        L = (1.0, 1.0, 0.1)
        x, y, _ = _rejilla(L, (N2, N2, 2))
        return np.minimum(_plano(x), _plano(y)), L
    if patron == "triangles":             # tres familias a 60°: prisma
        L = (1.0, np.sqrt(3.0), 0.1)
        x, y, _ = _rejilla(L, (N2, int(N2 * L[1]) // 2 * 2, 2))
        r3 = np.sqrt(3.0)
        return np.minimum.reduce([_plano(2 * y / r3), _plano(x + y / r3), _plano(-x + y / r3)]), L
    if patron == "honeycomb":             # hexágonos: prisma. Pared = equidistante de dos centros
        L = (np.sqrt(3.0), 3.0, 0.1)
        x, y, _ = _rejilla(L, (int(N2 * 1.0) // 2 * 2, int(N2 * L[1] / L[0]) // 2 * 2, 2))
        cen = np.array([[i * L[0] + j * L[0] / 2, j * 1.5] for i in range(-1, 3) for j in range(-1, 4)])
        d = np.sort(np.stack([np.hypot(x - a, y - b) for a, b in cen], -1), axis=-1)
        return d[..., 1] - d[..., 0], L
    if patron == "rectilinear":           # líneas alternas X / Y entre capas
        # Separación entre líneas a = w/rho y dos capas de altura h por periodo: en unidades de a, el
        # periodo en Z es 2·h·rho/w. Fijarlo daba el cortante entre capas 5 veces más rígido al 10 %.
        L = (1.0, 1.0, 2.0 * H_CAPA * rho / W_CORDON)
        x, y, z = _rejilla(L, (N2 // 2 * 2, N2 // 2 * 2, 16))
        return np.where(z < L[2] / 2, _plano(y), _plano(x)), L
    if patron == "gyroid":
        L = (2 * np.pi,) * 3
        x, y, z = _rejilla(L, (N3,) * 3)
        return np.abs(np.sin(x) * np.cos(y) + np.sin(y) * np.cos(z) + np.sin(z) * np.cos(x)), L
    if patron == "cubic":                 # cubos apoyados en un vértice: [111] del cubo = Z
        L = (np.sqrt(2.0), np.sqrt(6.0), np.sqrt(3.0))
        x, y, z = _rejilla(L, (N3 // 2 * 2, int(N3 * np.sqrt(3.0)) // 2 * 2, int(N3 * 1.225) // 2 * 2))
        e = np.array([[1, -1, 0], [1, 1, -2], [1, 1, 1]], float)
        e /= np.linalg.norm(e, axis=1, keepdims=True)
        # coordenadas del cubo = R^T·(x, y, z)
        return np.minimum.reduce([_plano(e[0, i] * x + e[1, i] * y + e[2, i] * z) for i in range(3)]), L
    raise ValueError(f"unknown pattern: {patron}")


def celda(patron, rho, **kw):
    """Ocupación de cada vóxel (0-1) a densidad rho. Con ocupación parcial en la pared, una pared más
    fina que un vóxel sigue conectada; con vóxeles binarios se rompía y la celda perdía su rigidez."""
    campo, L = _campo(patron, rho=rho, **kw)
    h = [l / n for l, n in zip(L, campo.shape)]
    grad = sum(np.gradient(campo, hh, axis=i) ** 2 for i, hh in enumerate(h) if campo.shape[i] > 4)
    ancho = float(np.median(np.sqrt(grad))) * min(h)
    lo, hi = float(campo.min()) - ancho, float(campo.max()) + ancho
    for _ in range(50):
        iso = 0.5 * (lo + hi)
        ocup = np.clip((iso - campo) / ancho + 0.5, 0.0, 1.0)
        if ocup.mean() < rho:
            lo = iso
        else:
            hi = iso
    return ocup, L


def _C_iso(E=1.0, nu=NU):
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    C = np.zeros((6, 6))
    C[:3, :3] = lam
    C[np.arange(3), np.arange(3)] = lam + 2 * mu
    C[np.arange(3, 6), np.arange(3, 6)] = mu
    return C


# Voigt: 0 xx, 1 yy, 2 zz, 3 yz, 4 xz, 5 xy. Deformación ingenieril en cortantes.
_IJ = [(0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1)]


def homogeneizar(ocupacion, L, contraste=1e-4, tol=2e-4, max_iter=3000):
    """Devuelve (C_efectiva 6x6, campos locales de deformación por caso de carga)."""
    N = ocupacion.shape
    h = [l / n for l, n in zip(L, N)]
    xi = [2 * np.pi * np.fft.fftfreq(n, d=hh) for n, hh in zip(N, h)]
    xi[2] = 2 * np.pi * np.fft.rfftfreq(N[2], d=h[2])
    K = np.meshgrid(*xi, indexing="ij")
    with np.errstate(all="ignore"):
        r = [np.tan(k * hh / 2) / hh for k, hh in zip(K, h)]
    nyq = np.zeros_like(K[0], dtype=bool)
    for k, hh in zip(K, h):
        nyq |= np.isclose(np.abs(k) * hh, np.pi)
    for a in r:
        a[nyq] = 0.0
    r2 = sum(a * a for a in r)
    r2[r2 == 0] = 1.0

    C_s = _C_iso()
    rho = float(ocupacion.mean())
    E0 = max(rho, 0.05) ** 0.5     # material de referencia: media geométrica aproximada
    lam0, mu0 = E0 * NU / ((1 + NU) * (1 - 2 * NU)), E0 / (2 * (1 + NU))
    a_ = 1.0 / mu0
    b_ = (lam0 + mu0) / (mu0 * (lam0 + 2 * mu0))
    pesos = (ocupacion + contraste * (1.0 - ocupacion)).astype(np.float32)
    solido = ocupacion > 0.5

    def tension(e):
        """e: (6, ...) con cortantes ingenieriles."""
        tr = C_s[0, 1] * (e[0] + e[1] + e[2])
        return pesos * np.stack([tr + 2 * C_s[3, 3] * e[0], tr + 2 * C_s[3, 3] * e[1],
                                 tr + 2 * C_s[3, 3] * e[2], C_s[3, 3] * e[3], C_s[3, 3] * e[4],
                                 C_s[3, 3] * e[5]])

    def gamma(t):
        """Proyección sobre deformaciones compatibles de media nula (Green del material de referencia)."""
        T = np.fft.rfftn(t, axes=(1, 2, 3))
        f = [T[0] * r[0] + T[5] * r[1] + T[4] * r[2],
             T[5] * r[0] + T[1] * r[1] + T[3] * r[2],
             T[4] * r[0] + T[3] * r[1] + T[2] * r[2]]
        rf = (f[0] * r[0] + f[1] * r[1] + f[2] * r[2]) / r2
        u = [(a_ * f[i] - b_ * rf * r[i]) / r2 for i in range(3)]
        E = np.stack([r[0] * u[0], r[1] * u[1], r[2] * u[2], r[1] * u[2] + r[2] * u[1],
                      r[0] * u[2] + r[2] * u[0], r[0] * u[1] + r[1] * u[0]])
        E[:, 0, 0, 0] = 0
        return np.fft.irfftn(E, s=N, axes=(1, 2, 3)).astype(np.float32)

    def prod(a, b):
        return float(np.sum(a * b))

    C_ef = np.zeros((6, 6))
    locales = []
    for caso in range(6):
        Em = np.zeros((6,) + N, dtype=np.float32)
        Em[caso] = 1.0
        b = -gamma(tension(Em))
        x = np.zeros_like(b)
        res = b.copy()
        p = res.copy()
        rr = prod(res, res)
        rr0 = max(rr, 1e-30)
        for _ in range(max_iter):
            Ap = gamma(tension(p))
            al = rr / max(prod(p, Ap), 1e-30)
            x += al * p
            res -= al * Ap
            rn = prod(res, res)
            if rn < tol * tol * rr0:
                break
            p = res + (rn / rr) * p
            rr = rn
        e = x + Em
        C_ef[:, caso] = tension(e).mean(axis=(1, 2, 3))
        locales.append(e[:, solido].astype(np.float32))
    return 0.5 * (C_ef + C_ef.T), locales


def _resistencias(C_ef, locales):
    """Tensión macroscópica por modo que lleva el p99 de Von Mises local a la unidad (E_sólido=1)."""
    S_ef = np.linalg.inv(C_ef)
    C_s = _C_iso()
    mu = C_s[3, 3]
    lam = C_s[0, 1]
    salida = {}
    for nombre, modo in (("xy", 0), ("z", 2), ("shear", 4), ("shear_xy", 5)):
        E = S_ef[:, modo]        # macro-deformación para tensión unidad en el modo
        e = sum(E[c] * locales[c] for c in range(6))
        tr = lam * (e[0] + e[1] + e[2])
        s = [tr + 2 * mu * e[0], tr + 2 * mu * e[1], tr + 2 * mu * e[2], mu * e[3], mu * e[4], mu * e[5]]
        vm = np.sqrt(0.5 * ((s[0] - s[1]) ** 2 + (s[1] - s[2]) ** 2 + (s[2] - s[0]) ** 2)
                     + 3 * (s[3] ** 2 + s[4] ** 2 + s[5] ** 2))
        salida[nombre] = float(1.0 / np.percentile(vm, 99))
    return salida


def calcular_patron(patron, densidades=DENSIDADES):
    C_s = _C_iso()
    filas = []
    for rho in densidades:
        ocup, L = celda(patron, rho)
        C_ef, loc = homogeneizar(ocup, L)
        S = np.linalg.inv(C_ef)
        fila = {
            "rho": float(ocup.mean()),
            "shear": float(0.5 * (C_ef[3, 3] + C_ef[4, 4]) / C_s[3, 3]), "shear_xy": float(C_ef[5, 5] / C_s[3, 3]),
            "E_xy": float(0.5 * (1 / S[0, 0] + 1 / S[1, 1])), "E_z": float(1 / S[2, 2]),
            "resistencia": _resistencias(C_ef, loc),
        }
        filas.append(fila)
        print(f"   {patron:12s} rho={fila['rho']:.3f}  E_xy={fila['E_xy']:.4f} E_z={fila['E_z']:.4f} "
              f"G_z={fila['shear']:.4f} G_xy={fila['shear_xy']:.4f}  S={ {k: round(v, 3) for k, v in fila['resistencia'].items()} }",
              flush=True)
    return {"tabla": filas}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", dest="salida", metavar="FILE", default="materials/infill_cells.json")
    ap.add_argument("--patterns", dest="patrones", metavar="PATTERN", nargs="*", default=["grid", "triangles", "honeycomb", "rectilinear", "gyroid", "cubic"])
    a = ap.parse_args()
    previo = json.load(open(a.salida)) if os.path.exists(a.salida) else {"patrones": {}}
    for p in a.patrones:
        previo["patrones"][p] = calcular_patron(p)
        with open(a.salida, "w") as f:
            json.dump(previo, f, indent=1)
