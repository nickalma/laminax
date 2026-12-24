"""
validation/bending.py  —  LAMINAX frente a ensayos de flexión publicados (ISO 178)
=================================================================================
En tracción manda la pared; en flexión mandan las pieles, que trabajan lejos de la fibra neutra.
Es la prueba más exigente para el mapa de material: si las pieles se emborronan con el relleno,
aquí se nota.

Fuente:
  [H21] Hodžić, Pandžić (2021). Influence of infill design on compressive and flexural mechanical
        properties of FDM printed PLA material. Proc. 32nd DAAAM Int. Symp., 0191-0199.
        DOI 10.2507/32nd.daaam.proceedings.029. PLA (3D Republika), Ultimaker 3, Cura 4.8 perfil
        «Normal 0,15», patrones Triangles, Grid y Gyroid (también Octet y Concentric, que LAMINAX no
        calcula) al 20/40/60/80 % y macizo. Valores leídos de las etiquetas de las figuras 13 y 15.

Barra de 80 × 10 × 4 mm impresa plana. Flexión en tres puntos con luz 64 mm (16·h), planteada al
revés, que es el mismo problema estático: se fija la tira de 2 mm bajo el punzón (por simetría esa
sección no gira) y se empuja hacia arriba con F/2 en cada apoyo (tiras de 1 mm en la cara inferior).
Así los apoyos son fuerzas y no coartan el giro. Fijar las tiras de apoyo, aunque sea en una sola
dirección, las convierte en medio empotramiento: la barra sale casi el doble de rígida.
  · E_f = L³·F / (4·b·h³·δ), con δ = subida media de las tiras de apoyo menos la de la cara
    inferior bajo el punzón.
  · σ_f predicha = 3·F·L / (2·b·h²) × FoS de la pieza (primer fallo local, lineal).

Uso:
  python validation/bending.py
  python validation/bending.py --cases F100 F_TR20
  python validation/bending.py --table
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import time

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.dirname(AQUI)
sys.path.insert(0, MOTOR)
sys.path.insert(0, AQUI)
from literature import MAT, PY, TRABAJO, filas_comparacion, imprimir, laminar_caso  # noqa: E402

L_BARRA, B, H = 80.0, 10.0, 4.0
LUZ = 64.0
APOYO_MM, CARGA_MM = 1.0, 2.0
FUERZA_N = 100.0

# Etiquetas de las figuras 15 (E_f, GPa) y 13 (σ_f, MPa) de [H21]; media de 5 probetas, sin desviación.
_MED = {
    "triangles": ([3.73, 4.43, 4.79, 4.99], [59.6, 63.5, 68.5, 76.0]),
    "grid": ([4.33, 4.53, 4.66, 4.99], [64.2, 69.1, 69.8, 76.8]),
    "gyroid": ([4.24, 4.59, 4.76, 5.01], [62.1, 68.7, 73.1, 75.8]),
}
_CORTO = {"triangles": "TR", "grid": "GR", "gyroid": "GY"}
CASOS = {"F100": {"material": "pla", "patron": "zigzag", "relleno": 100, "E": 5.54, "Rm": 90.5}}
for _p, (_E, _S) in _MED.items():
    for _r, _e, _s in zip((20, 40, 60, 80), _E, _S):
        CASOS[f"F_{_CORTO[_p]}{_r}"] = {"material": "pla", "patron": _p, "relleno": _r, "E": _e, "Rm": _s}


def barra_stl(ruta):
    """Barra con las caras superior e inferior partidas en tiras en x, para poder elegir los apoyos
    y la carga como triángulos del STL (como hace la interfaz). Devuelve los índices de cada región."""
    c = L_BARRA / 2
    xs = sorted({0.0, L_BARRA, c - LUZ / 2 - APOYO_MM / 2, c - LUZ / 2 + APOYO_MM / 2,
                 c + LUZ / 2 - APOYO_MM / 2, c + LUZ / 2 + APOYO_MM / 2, c - CARGA_MM / 2, c + CARGA_MM / 2})
    tris, region = [], {"apoyo_izq": [], "apoyo_der": [], "carga": []}

    def quad(p0, p1, p2, p3, nombre=None):
        # p0..p3 en sentido antihorario visto desde fuera
        for t in ((p0, p1, p2), (p0, p2, p3)):
            if nombre:
                region[nombre].append(len(tris))
            tris.append(t)

    for x0, x1 in zip(xs[:-1], xs[1:]):
        xm = 0.5 * (x0 + x1)
        abajo = ("apoyo_izq" if abs(xm - (c - LUZ / 2)) < 1e-6 else
                 "apoyo_der" if abs(xm - (c + LUZ / 2)) < 1e-6 else None)
        arriba = "carga" if abs(xm - c) < 1e-6 else None
        quad((x0, 0, 0), (x0, B, 0), (x1, B, 0), (x1, 0, 0), abajo)           # z = 0, normal -Z
        quad((x0, 0, H), (x1, 0, H), (x1, B, H), (x0, B, H), arriba)          # z = H, normal +Z
        quad((x0, 0, 0), (x1, 0, 0), (x1, 0, H), (x0, 0, H))                  # y = 0, normal -Y
        quad((x0, B, 0), (x0, B, H), (x1, B, H), (x1, B, 0))                  # y = B, normal +Y
    quad((0, 0, 0), (0, 0, H), (0, B, H), (0, B, 0))                          # x = 0
    quad((L_BARRA, 0, 0), (L_BARRA, B, 0), (L_BARRA, B, H), (L_BARRA, 0, H))  # x = L
    T = np.array(tris, dtype=np.float32)
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True)
    with open(ruta, "wb") as f:
        f.write(b"LAMINAX barra ISO 178".ljust(80, b" ") + struct.pack("<I", len(T)))
        for ni, ti in zip(n, T):
            f.write(struct.pack("<12fH", *ni, *ti.ravel(), 0))
    # volumen con signo: comprueba que las normales salen hacia fuera
    vol = np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6
    if abs(vol - L_BARRA * B * H) > 1e-3:
        raise RuntimeError(f"The bar has volume {vol:.3f} (expected {L_BARRA * B * H}).")
    return region


def config_caso(clave, c, stl, gcode, carpeta, region):
    rel = lambda r: os.path.relpath(r, MOTOR)
    cfg = {
        "archivos": {
            "input_gcode": rel(gcode), "input_stl": rel(stl),
            "output_xdmf": rel(os.path.join(carpeta, "resultados.xdmf")),
            "output_report": rel(os.path.join(carpeta, "reporte.json")),
            "output_pdf": rel(os.path.join(carpeta, "informe.pdf")),
        },
        "fabricacion": {"densidad_g_cm3": 1.24, "precio_filamento_eur_kg": 20.0, "coste_maquina_eur_h": 0.5,
                        "coste_fijo_eur": 0.0, "margen": 0.0},
        "informe": {"empresa": "LAMINAX", "cliente": "Validación", "proyecto": f"Barra ISO 178 {clave}",
                    "referencia": f"VAL-{clave}", "revision": "A", "ingeniero": "", "logo_path": "",
                    "fos_objetivo": 1.0},
        "malla": {"orden_elemento": 2, "objetivo_malla_mm": 0.7, "res_material_mm": 0.5,
                  "escala_homogenizacion_mm": 3.0, "suavizado_material_mm": 0.0, "presupuesto_tets": 400000},
        "condiciones_impresion": {"patron_infill": c["patron"]},
        "condiciones_contorno": {
            "anclajes": [{"nombre": "Punzón", "tipo": "region", "triangulos": region["carga"],
                          "union": {"tipo": "ideal"}}],
            "fuerzas": [
                {"nombre": "Apoyo izquierdo", "tipo": "region", "triangulos": region["apoyo_izq"],
                 "vector_N": [0.0, 0.0, FUERZA_N / 2]},
                {"nombre": "Apoyo derecho", "tipo": "region", "triangulos": region["apoyo_der"],
                 "vector_N": [0.0, 0.0, FUERZA_N / 2]},
            ],
        },
        "carga_termica": {"activar": False, "delta_T_Celsius": 0.0},
    }
    ruta = os.path.join(carpeta, "config.json")
    with open(ruta, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    return ruta


def medir(carpeta):
    from web_export import leer
    with open(os.path.join(carpeta, "reporte.json")) as f:
        rep = json.load(f)
    _, a = leer(os.path.join(carpeta, "resultados_web.bin"))
    X = a["puntos"].reshape(-1, 3).astype(float)
    u = a["campo:u"].reshape(-1, 3).astype(float)
    xc = 0.5 * (X[:, 0].min() + X[:, 0].max())
    abajo = X[:, 2] < X[:, 2].min() + 0.05

    def uz(x, ancho):
        return float(u[abajo & (np.abs(X[:, 0] - x) < ancho / 2), 2].mean())

    apoyos = 0.5 * (uz(xc - LUZ / 2, APOYO_MM) + uz(xc + LUZ / 2, APOYO_MM))
    delta = apoyos - uz(xc, 1.2)
    E_f = LUZ ** 3 * FUERZA_N / (4 * B * H ** 3 * delta) / 1000
    sigma = 3 * FUERZA_N * LUZ / (2 * B * H ** 2)
    r = rep["resultados"]
    return {
        "delta_mm": delta, "E_f_GPa": E_f, "sigma_nominal_MPa": sigma,
        "fos": r["factor_seguridad_estructural"], "sigma_f_MPa": sigma * r["factor_seguridad_estructural"],
        "fos_paredes": r.get("factor_seguridad_paredes_pieles"), "fos_relleno": r.get("factor_seguridad_relleno"),
        "saturado": r.get("factor_seguridad_saturado"),
        "n_tets": rep["modelo"]["n_elementos"], "h_mm": rep["modelo"]["tamano_elemento_mm"],
        "equilibrio_pct": rep["verificacion_equilibrio"]["error_relativo_pct"],
    }


def correr(clave):
    c = CASOS[clave]
    carpeta = os.path.join(TRABAJO, clave)
    os.makedirs(carpeta, exist_ok=True)
    stl = os.path.join(TRABAJO, "barra_iso178.stl")
    region = barra_stl(stl)
    gcode = os.path.join(carpeta, "probeta.gcode")
    laminar_caso(c, stl, gcode)
    cfg = config_caso(clave, c, stl, gcode, carpeta, region)
    t = time.perf_counter()
    with open(os.path.join(carpeta, "log.txt"), "w") as log:
        r = subprocess.run([PY, "analyze.py", "--config", os.path.relpath(cfg, MOTOR), "--mat", MAT],
                           cwd=MOTOR, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise SystemExit(f"❌ {clave}: the analysis failed (see {carpeta}/log.txt)")
    m = medir(carpeta) | {"segundos": round(time.perf_counter() - t)}
    with open(os.path.join(carpeta, "measured.json"), "w") as f:
        json.dump(m, f, indent=2)
    print(f"   {clave}: E_f {m['E_f_GPa']:.2f} GPa, σ_f {m['sigma_f_MPa']:.1f} MPa, {m['n_tets']:,} tets, "
          f"{m['segundos']} s")
    return m


def tabla():
    res = {}
    for k in CASOS:
        ruta = os.path.join(TRABAJO, k, "measured.json")
        if os.path.exists(ruta):
            with open(ruta) as f:
                res[k] = json.load(f)
    filas = filas_comparacion(CASOS, res, lambda c: "F100", lambda m: m["E_f_GPa"],
                              lambda m: m["sigma_nominal_MPa"])
    with open(os.path.join(AQUI, "results_bending.json"), "w") as f:
        json.dump({"fuerza_N": FUERZA_N, "luz_mm": LUZ, "material": MAT, "filas": filas}, f, indent=2,
                  ensure_ascii=False)
    imprimir(filas)
    return filas


def figura(filas):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    por = {f["caso"]: f for f in filas}
    colores = {"TR": "#2b6cb0", "GR": "#c05621", "GY": "#2f855a"}
    fig, ejes = plt.subplots(1, 2, figsize=(9, 3.6), constrained_layout=True)
    for ax, (clave, titulo) in zip(ejes, (("E", "Bending: E_f / E_f(100 %)"), ("Rm", "Bending: σ_f / σ_f(100 %)"))):
        rel = [20, 40, 60, 80, 100]
        for p, col in colores.items():
            ks = [f"F_{p}{r}" for r in rel[:-1]] + ["F100"]
            ax.plot(rel, [por[k][f"{clave}_rel_medido"] for k in ks], "o-", color=col, label=f"{p} measured")
            ax.plot(rel, [por[k][f"{clave}_rel_pred"] for k in ks], "s--", color=col, alpha=0.7,
                    label=f"{p} LAMINAX")
        ax.set_title(titulo, fontsize=10)
        ax.set_xlabel("Infill (%)")
        ax.set_xticks(rel)
        ax.set_ylim(0.6, 1.05)
        ax.grid(alpha=0.3)
    ejes[1].legend(fontsize=7, ncol=2, loc="lower right")
    ruta = os.path.join(AQUI, "bending.png")
    fig.savefig(ruta, dpi=160)
    return ruta


def main():
    ap = argparse.ArgumentParser(description="LAMINAX against published bending tests (ISO 178)")
    ap.add_argument("--cases", nargs="*", default=list(CASOS))
    ap.add_argument("--table", action="store_true")
    args = ap.parse_args()
    if not args.table:
        for k in args.cases:
            print(f"▶ {k}")
            correr(k)
    print(f"\nFigure: {figura(tabla())}")


if __name__ == "__main__":
    main()
