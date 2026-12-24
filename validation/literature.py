"""
validation/literature.py  —  LAMINAX frente a ensayos publicados
=================================================================
Reproduce ensayos de tracción de la literatura con su misma geometría y sus mismos ajustes de
laminado, y compara lo que predice LAMINAX con lo que midieron. Esto NO es la verificación
(verification/: el código resuelve bien las ecuaciones); es validación: ¿se parece el modelo a
la realidad?

Fuentes (mismo laboratorio, Universidad de Sarajevo; Ultimaker S3, Cura 4.8, perfil «Normal 0,15»):
  [P21a] Pandžić, Hodžić, Kadrić (2021). TEM Journal 10(3):1195-1201. DOI 10.18421/TEM103-25.
         Tough PLA, patrón Triangles 45°, relleno 20/60/80/100 %. Tabla 3.
  [P21b] Pandžić, Hodžić (2021). IOP Conf. Ser. Mater. Sci. Eng. 1208:012019.
         DOI 10.1088/1757-899X/1208/1/012019. PLA y Tough PLA al 60 %, siete patrones. Tabla 2/3.
Probeta ISO 527-2 de las figuras de [P21b]: 155 mm, zona estrecha 80 × 10 × 4 mm, 108,5 mm entre
cabezas de 20 mm.

Qué se compara y por qué así:
  · El filamento de cada laboratorio es distinto del de materials/pla.json, así que el número
    absoluto no dice mucho del modelo. Lo que sí predice LAMINAX es cuánto pierde la pieza al quitar
    relleno o al cambiar de patrón: se compara E/E(100 %) y Rm/Rm(100 %), y entre patrones
    E/E(Triangles). El absoluto se enseña también, sin ajustar nada.
  · E «aparente»: tensión nominal F/(10·4) entre deformación media en una base de 50 mm centrada
    (extensómetro). Se da también la de mordazas (115 mm) por si el ensayo no usó extensómetro.
  · Rm predicha = tensión nominal × FoS de la pieza (primer fallo local, análisis lineal). Un
    ensayo de tracción rompe después de plastificar, así que se espera que el modelo quede corto.

Uso:
  python validation/literature.py                 # todos los casos
  python validation/literature.py --cases A100 A20
  python validation/literature.py --table         # solo rehace la tabla con lo ya calculado
"""
import argparse
import json
import os
import subprocess
import sys
import time

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.dirname(AQUI)
sys.path.insert(0, MOTOR)
PY = sys.executable
TRABAJO = os.path.join(AQUI, "cases")
MAT = "materials/pla.json"

TENSION_MPA = 10.0        # lineal: solo fija la escala; con esto el FoS no satura (<15)


def c_fuerza(geom):
    return TENSION_MPA * GEOMETRIAS[geom]["area"]
# Probetas. base_ext: base del extensómetro (o de la DIC). entre_cabezas: tramo libre entre mordazas.
GEOMETRIAS = {
    "iso527": {"largo": 155.0, "cabeza": 20.0, "estrecha": 10.0, "espesor": 4.0, "recto": 80.0,
               "entre_cabezas": 108.5, "base_ext": 50.0},
    # ASTM D638 tipo IV con el espesor de [G20] (2 mm): radio 14, zona estrecha 33 mm, cabezas 19 mm
    "astm_iv": {"largo": 115.0, "cabeza": 19.0, "estrecha": 6.0, "espesor": 2.0, "recto": 33.0,
                "radio": 14.0, "base_ext": 25.0},
}
for _g in GEOMETRIAS.values():
    _d = (_g["cabeza"] - _g["estrecha"]) / 2
    if "radio" in _g:
        _g["entre_cabezas"] = _g["recto"] + 2 * np.sqrt(_g["radio"] ** 2 - (_g["radio"] - _d) ** 2)
    _g["area"] = _g["estrecha"] * _g["espesor"]

# Perfil «Normal 0,15» de Cura 4.8 para Ultimaker S3 / Ultimaker 3 con AA 0.4, el que usaron los
# artículos (resources/quality/ultimaker_s3 y ultimaker3 en la rama 4.8 de Cura; el Cura 5.1
# instalado cambió las anchuras). Línea 0,35 (0,875·boquilla), pared interior 0,30, relleno 0,42 en
# PLA y 0,45 en Tough PLA; pared de 1,0 mm (3 líneas) en PLA y 1,23 mm (4 líneas) en Tough PLA, que
# es lo que declara [P21a]; pieles de 1,0 y 1,2 mm; primera capa 0,2; relleno en zigzag por encima
# del 80 %.
PERFIL = {
    "pla": {"pieles_mm": 1.0, "paredes": 3, "relleno_w": 0.42, "temp": 200, "velocidad": 70},
    "tpla": {"pieles_mm": 1.2, "paredes": 4, "relleno_w": 0.45, "temp": 215, "velocidad": 45},
    # [G20]: Creality Ender-3 con Cura 4.0 (fdmprinter + creality_ender3 de la rama 4.0): línea 0,4 en
    # todo, pared de 1,2 mm (3 líneas, lo que declara el artículo), pieles de 0,6 mm (por defecto de
    # la Ender-3), flujos al 100 %, 200 °C, 60 mm/s.
    "ender3": {"pieles_mm": 0.6, "paredes": 3, "relleno_w": 0.4, "linea": 0.4, "pared_int": 0.4,
               "flujo_piel": 100, "flujo_macizo_um": False, "solape_relleno_mm": 0.04, "solape_piel_mm": 0.02,
               "temp": 200, "velocidad": 60},
}
LINEA_MM, PARED_INT_MM = 0.35, 0.30

# medido: E en GPa y Rm en MPa (media de 5 probetas en [P21a], de 3 en [P21b]; no dan desviación)
CASOS = {
    # Al 100 % Cura imprime la pieza entera como piel a ±45° (slice_part.py aplica la regla): el patrón da igual
    "A100": {"fuente": "P21a", "material": "tpla", "patron": "zigzag", "relleno": 100, "E": 2.5, "Rm": 49.5},
    "A80": {"fuente": "P21a", "material": "tpla", "patron": "triangles", "relleno": 80, "E": 2.2, "Rm": 41.6},
    "A60": {"fuente": "P21a", "material": "tpla", "patron": "triangles", "relleno": 60, "E": 2.1, "Rm": 38.9},
    "A20": {"fuente": "P21a", "material": "tpla", "patron": "triangles", "relleno": 20, "E": 1.9, "Rm": 35.4},
    "B_T": {"fuente": "P21b", "material": "pla", "patron": "triangles", "relleno": 60, "E": 2.2, "Rm": 39.90},
    "B_G": {"fuente": "P21b", "material": "pla", "patron": "grid", "relleno": 60, "E": 2.3, "Rm": 45.53},
    "B_CU": {"fuente": "P21b", "material": "pla", "patron": "cubic", "relleno": 60, "E": 2.2, "Rm": 39.47},
}
# [G20] Gonabadi, Yadav, Bull (2020), Int J Adv Manuf Technol 111:695-709, DOI 10.1007/s00170-020-06138-4.
# Universidad de Newcastle: otro laboratorio, otra impresora (Ender-3) y E medido con DIC. Tabla 5
# (Grid, relleno 25-100 %) y tabla 6 (patrones al 50 %); medias de 5 probetas, desviación ±0,05 GPa.
_G = {"fuente": "G20", "material": "ender3", "geom": "astm_iv", "ref": "G100"}
CASOS |= {
    "G100": _G | {"patron": "grid", "relleno": 100, "E": 2.75, "Rm": 38.0},
    "G75": _G | {"patron": "grid", "relleno": 75, "E": 2.5, "Rm": 36.0},
    "G50": _G | {"patron": "grid", "relleno": 50, "E": 2.15, "Rm": 30.0},
    "G25": _G | {"patron": "grid", "relleno": 25, "E": 2.05, "Rm": 29.0},
    "G50_GY": _G | {"patron": "gyroid", "relleno": 50, "E": 2.2, "Rm": 30.0},
    "G50_TR": _G | {"patron": "triangles", "relleno": 50, "E": 2.15, "Rm": 31.0},
}


def probeta_stl(ruta, geom="iso527"):
    """Halterio con arcos tangentes entre la zona estrecha y las cabezas, eje largo en X."""
    import pyvista as pv
    g = GEOMETRIAS[geom]
    L, b1, b2 = g["largo"], g["estrecha"], g["cabeza"]
    t = (g["entre_cabezas"] - g["recto"]) / 2          # longitud de la transición
    d = (b2 - b1) / 2                                  # cuánto crece la anchura a cada lado
    r = (t ** 2 + d ** 2) / (2 * d)                    # arco tangente al tramo recto
    x0 = g["recto"] / 2
    xs = np.linspace(0, t, 25)
    ys = b1 / 2 + r - np.sqrt(np.maximum(r ** 2 - xs ** 2, 0))
    # media silueta superior de izquierda a derecha, luego la inferior de vuelta
    arriba = np.r_[[[-L / 2, b2 / 2]], np.c_[-(x0 + xs[::-1]), ys[::-1]], np.c_[x0 + xs, ys], [[L / 2, b2 / 2]]]
    contorno = np.r_[arriba, arriba[::-1] * [1, -1]]
    _, idx = np.unique(np.round(contorno, 6), axis=0, return_index=True)
    contorno = contorno[np.sort(idx)]
    pts = np.c_[contorno, np.zeros(len(contorno))]
    cara = pv.PolyData(pts, faces=np.r_[len(pts), np.arange(len(pts))]).triangulate()
    solido = cara.extrude((0, 0, g["espesor"]), capping=True).triangulate().clean()
    solido = solido.translate((L / 2, b2 / 2, 0))      # todo en coordenadas positivas, como un CAD
    if solido.n_open_edges:
        raise RuntimeError(f"The coupon is not watertight ({solido.n_open_edges} open edges).")
    solido.save(ruta, binary=True)
    return solido.volume


def laminar_caso(c, stl, gcode):
    from slice_part import _PASADAS, laminar
    p = PERFIL[c["material"]]
    capa = 0.15
    n_piel = int(np.ceil(round(p["pieles_mm"] / capa, 4)))
    relleno = c["relleno"]
    w_rel = p["relleno_w"]
    extra = {
        "wall_line_width_0": p.get("linea", LINEA_MM), "wall_line_width_x": p.get("pared_int", PARED_INT_MM),
        "skin_line_width": p.get("linea", LINEA_MM),
        "infill_line_width": w_rel,
        # la misma fórmula que fdmprinter, con la anchura de relleno del perfil
        "infill_line_distance": round(w_rel * 100.0 / relleno * _PASADAS.get(c["patron"], 1), 4),
        "layer_height_0": 0.2,
        # initial_bottom_layers: en la línea de comandos CuraEngine no lo recalcula desde
        # bottom_layers y se queda en su valor por defecto (6)
        "top_layers": n_piel, "bottom_layers": n_piel, "initial_bottom_layers": n_piel,
        "skin_material_flow": p.get("flujo_piel", 95),
        # Ultimaker baja el flujo del relleno casi macizo (ultimaker.def.json); fdmprinter no
        "infill_material_flow": (round((1.95 - relleno / 100) * 100 if relleno > 95 else 100, 1)
                                 if p.get("flujo_macizo_um", True) else 100),
        "zig_zaggify_infill": "true",
        # Los solapes en mm son ajustes calculados (fdmprinter): en CLI hay que darlos resueltos.
        # Ultimaker: relleno 0 % y piel 10 %; fdmprinter 4.0: 10 % y 5 % de 0,4 mm.
        "infill_overlap_mm": p.get("solape_relleno_mm", 0.0),
        "skin_overlap_mm": p.get("solape_piel_mm", round(0.5 * (LINEA_MM + PARED_INT_MM) * 0.10, 4)),
        "material_bed_temperature": 60,
        "mesh_position_x": 30, "mesh_position_y": 100,
    }
    laminar(stl, gcode, relleno=relleno, patron=c["patron"], capa=capa, perimetros=c.get("perimetros", p["paredes"]),
            temp=p["temp"], velocidad=p["velocidad"], boquilla=0.4, cama=330, ajustes_extra=extra)


def config_caso(clave, c, stl, gcode, carpeta):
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
        "informe": {"empresa": "LAMINAX", "cliente": "Validación", "proyecto": f"Probeta ISO 527-2 {clave}",
                    "referencia": f"VAL-{clave}", "revision": "A", "ingeniero": "", "logo_path": "",
                    "fos_objetivo": 1.0},
        # Paredes de 0,8 mm y pieles de 1 mm en 4 mm de espesor: hace falta un elemento del orden
        # del cordón, no el nivel por defecto (2,5 w), o las pieles se emborronan con el relleno.
        "malla": {"orden_elemento": 2, "objetivo_malla_mm": 0.7, "res_material_mm": 0.5,
                  "escala_homogenizacion_mm": 3.0, "suavizado_material_mm": 0.0, "presupuesto_tets": 400000},
        "condiciones_impresion": {"patron_infill": c["patron"]},
        "condiciones_contorno": {
            "anclajes": [{"nombre": "Mordaza fija", "tipo": "end", "cara": "X_min", "union": {"tipo": "ideal"}}],
            "fuerzas": [{"nombre": "Tracción", "tipo": "end", "cara": "X_max", "vector_N": [c_fuerza(c.get("geom", "iso527")), 0.0, 0.0]}],
        },
        "carga_termica": {"activar": False, "delta_T_Celsius": 0.0},
    }
    ruta = os.path.join(carpeta, "config.json")
    with open(ruta, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    return ruta


def medir(carpeta, geom="iso527"):
    """E aparente (extensómetro y mordazas) y Rm predicha a partir de lo que deja el solver."""
    from web_export import leer
    with open(os.path.join(carpeta, "reporte.json")) as f:
        rep = json.load(f)
    cab, a = leer(os.path.join(carpeta, "resultados_web.bin"))
    X = a["puntos"].reshape(-1, 3).astype(float)
    u = a["campo:u"].reshape(-1, 3).astype(float)
    xc = 0.5 * (X[:, 0].min() + X[:, 0].max())

    def ux_medio(x):
        cerca = np.abs(X[:, 0] - x) < 0.6
        return float(u[cerca, 0].mean())

    g = GEOMETRIAS[geom]
    sigma = c_fuerza(geom) / g["area"]
    base = g["base_ext"]
    eps_ext = (ux_medio(xc + base / 2) - ux_medio(xc - base / 2)) / base
    # mordazas: el tramo libre entre cabezas (108,5 mm) es lo que mide el travesaño
    lm = g["entre_cabezas"]
    eps_mor = (ux_medio(xc + lm / 2) - ux_medio(xc - lm / 2)) / lm
    r = rep["resultados"]
    return {
        "E_ext_GPa": sigma / eps_ext / 1000, "E_mordazas_GPa": sigma / eps_mor / 1000,
        "fos": r["factor_seguridad_estructural"], "Rm_MPa": sigma * r["factor_seguridad_estructural"],
        "fos_paredes": r.get("factor_seguridad_paredes_pieles"), "fos_relleno": r.get("factor_seguridad_relleno"),
        "masa_g": rep.get("fabricacion", {}).get("masa_g"),
        "n_tets": rep["modelo"]["n_elementos"], "h_mm": rep["modelo"]["tamano_elemento_mm"],
        "equilibrio_pct": rep["verificacion_equilibrio"]["error_relativo_pct"],
        "densidad_pieza": rep["modelo"].get("densidad_pieza"),
    }


def correr(clave):
    c = CASOS[clave]
    carpeta = os.path.join(TRABAJO, clave)
    os.makedirs(carpeta, exist_ok=True)
    geom = c.get("geom", "iso527")
    stl = os.path.join(TRABAJO, f"probeta_{geom}.stl")
    if not os.path.exists(stl):
        print(f"   coupon: {probeta_stl(stl, geom):.1f} mm³")
    gcode = os.path.join(carpeta, "probeta.gcode")
    laminar_caso(c, stl, gcode)
    cfg = config_caso(clave, c, stl, gcode, carpeta)
    t = time.perf_counter()
    with open(os.path.join(carpeta, "log.txt"), "w") as log:
        r = subprocess.run([PY, "analyze.py", "--config", os.path.relpath(cfg, MOTOR), "--mat", MAT],
                           cwd=MOTOR, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise SystemExit(f"❌ {clave}: the analysis failed (see {carpeta}/log.txt)")
    m = medir(carpeta, geom) | {"segundos": round(time.perf_counter() - t)}
    with open(os.path.join(carpeta, "measured.json"), "w") as f:
        json.dump(m, f, indent=2)
    print(f"   {clave}: E {m['E_ext_GPa']:.2f} GPa, Rm {m['Rm_MPa']:.1f} MPa, "
          f"{m['n_tets']:,} tets, {m['segundos']} s")
    return m


def filas_comparacion(casos, res, ref_de, modulo, tension):
    """Filas medido / predicho. La rotura predicha es la de la envolvente (pared y piel), que es lo
    que mide un ensayo (carga máxima); el primer daño del relleno va aparte. «calibrado» es lo que
    predice el mismo modelo con las resistencias escaladas para reproducir la probeta de referencia de
    su serie (la calibración inversa de calibrate.py, que con un solo factor es una regla de tres)."""
    filas = []
    for k, c in casos.items():
        if k not in res:
            continue
        m = res[k]
        s0 = tension(m)
        dano = None if m["fos_relleno"] is None or m["fos_relleno"] >= 15 else round(s0 * m["fos_relleno"], 2)
        fila = {"caso": k, "fuente": c.get("fuente"), "patron": c["patron"], "relleno": c["relleno"],
                "E_medido": c["E"], "E_pred": round(modulo(m), 3),
                "Rm_medido": c["Rm"], "Rm_pred": round(s0 * m["fos_paredes"], 2), "Rm_dano_relleno": dano}
        ref = ref_de(c)
        if ref in res:
            cr, mr = casos[ref], res[ref]
            k_cal = cr["Rm"] / (tension(mr) * mr["fos_paredes"])
            fila |= {"referencia": ref,
                     "E_rel_medido": round(c["E"] / cr["E"], 3), "E_rel_pred": round(modulo(m) / modulo(mr), 3),
                     "Rm_rel_medido": round(c["Rm"] / cr["Rm"], 3),
                     "Rm_rel_pred": round(m["fos_paredes"] * s0 / (mr["fos_paredes"] * tension(mr)), 3),
                     "Rm_calibrado": round(k_cal * s0 * m["fos_paredes"], 2),
                     "Rm_dano_calibrado": None if dano is None else round(k_cal * dano, 2)}
            fila["error_E_rel_pct"] = round(100 * (fila["E_rel_pred"] / fila["E_rel_medido"] - 1), 1)
            fila["error_Rm_calibrado_pct"] = round(100 * (fila["Rm_calibrado"] / c["Rm"] - 1), 1)
        fila["error_E_abs_pct"] = round(100 * (fila["E_pred"] / c["E"] - 1), 1)
        fila["error_Rm_abs_pct"] = round(100 * (fila["Rm_pred"] / c["Rm"] - 1), 1)
        filas.append(fila)
    return filas


def imprimir(filas):
    print(f"\n{'case':7} {'inf.':>5} {'pattern':10} | {'E exp':>5} {'pred':>5} {'err':>5} {'rel.err':>7} | "
          f"{'Rm exp':>6} {'pred':>5} {'err':>5} | {'calibr.':>7} {'err':>5} | {'infill dmg':>10}")
    for f in filas:
        v = lambda clave, fmt: (fmt % f[clave]) if f.get(clave) is not None else "—"
        print(f"{f['caso']:7} {f['relleno']:>4}% {f['patron']:10} | {f['E_medido']:>5.2f} {f['E_pred']:>5.2f} "
              f"{v('error_E_abs_pct', '%+.0f%%'):>5} {v('error_E_rel_pct', '%+.0f%%'):>7} | "
              f"{f['Rm_medido']:>6.1f} {f['Rm_pred']:>5.1f} {v('error_Rm_abs_pct', '%+.0f%%'):>5} | "
              f"{v('Rm_calibrado', '%.1f'):>7} {v('error_Rm_calibrado_pct', '%+.0f%%'):>5} | "
              f"{v('Rm_dano_calibrado', '%.1f'):>10}")


def tabla():
    res = {}
    for k in CASOS:
        ruta = os.path.join(TRABAJO, k, "measured.json")
        if os.path.exists(ruta):
            with open(ruta) as f:
                res[k] = json.load(f)
    filas = filas_comparacion(CASOS, res, lambda c: c.get("ref", "A100" if c["fuente"] == "P21a" else "B_T"),
                              lambda m: m["E_ext_GPa"], lambda m: m["Rm_MPa"] / m["fos"])
    with open(os.path.join(AQUI, "results_literature.json"), "w") as f:
        json.dump({"tension_nominal_MPa": TENSION_MPA, "material": MAT, "filas": filas}, f, indent=2, ensure_ascii=False)
    imprimir(filas)
    return filas


def figura(filas):
    """E/E(100 %) y Rm/Rm(100 %) frente al relleno: medido y predicho, en las dos series de densidad."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    por = {f["caso"]: f for f in filas}
    series = (("A", (20, 60, 80, 100), "[P21a] Sarajevo, Tough PLA", "#2b6cb0"),
              ("G", (25, 50, 75, 100), "[G20] Newcastle, PLA", "#c05621"))
    fig, ejes = plt.subplots(1, 2, figsize=(9, 3.6), constrained_layout=True)
    for ax, (clave, titulo) in zip(ejes, (("E", "Relative stiffness  E / E(100 %)"),
                                         ("Rm", "Relative strength  Rm / Rm(100 %)"))):
        for pre, rel, etiqueta, color in series:
            ks = [f"{pre}{r}" for r in rel]
            if not all(k in por and f"{clave}_rel_pred" in por[k] for k in ks):
                continue
            ax.plot(rel, [por[k][f"{clave}_rel_medido"] for k in ks], "o-", color=color,
                    label=f"{etiqueta}, measured")
            ax.plot(rel, [por[k][f"{clave}_rel_pred"] for k in ks], "s--", color=color, alpha=0.7,
                    label=f"{etiqueta}, LAMINAX")
        ax.set_title(titulo, fontsize=10)
        ax.set_xlabel("Infill (%)")
        ax.set_xticks((20, 40, 60, 80, 100))
        ax.set_ylim(0.6, 1.05)
        ax.grid(alpha=0.3)
    ejes[1].legend(fontsize=7, loc="lower right")
    ruta = os.path.join(AQUI, "literature.png")
    fig.savefig(ruta, dpi=160)
    return ruta


def main():
    ap = argparse.ArgumentParser(description="LAMINAX against published tension tests")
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
