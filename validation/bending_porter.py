"""
validation/bending_porter.py  —  rigidez a flexión frente a [P19]
=================================================================
  [P19] Porter, Cain, Fox, Harvey (2019). Influence of infill properties on flexural rigidity of
        3D-printed structural members. Virtual and Physical Prototyping 14(2), 148-159.
        DOI 10.1080/17452759.2018.1537064. PolyLite PLA, LulzBot Taz 6, Cura LulzBot 2.6.66.

Es el ensayo que hacía falta para la flexión: declara las pieles (2 capas abajo, 3 arriba, 0,6375 mm
cada una), barre el relleno de 0 a 100 % y mide la rigidez EI con la pendiente de los primeros
0,4 mm de flecha (lineal). Viga de 177,8 × 25,4 × 2,55 mm impresa plana, luz 101,6 mm, rejilla ±45°.

Tabla 1 del artículo: capa 0,2125 mm, primera capa 0,425 mm, línea 0,5 mm, boquilla 0,5 mm,
filamento 2,85 mm, 205 °C. NO declara el número de paredes: se supone 2 (pared de 1 mm, el valor por
defecto de Cura LulzBot). Los valores medidos son la media de las dos caras en flexión en tres
puntos: 20 % y 100 % salen del texto y la tabla 3; el resto, leídos de la figura 7(a) (±2).

Uso:
  python validation/bending_porter.py
  python validation/bending_porter.py --cases P0 P20 P100
  python validation/bending_porter.py --table
  python validation/bending_porter.py --mat materials/pla_polylite.json   # con el módulo del fabricante
"""
import argparse
import json
import os
import subprocess
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.dirname(AQUI)
sys.path.insert(0, MOTOR)
sys.path.insert(0, AQUI)
import bending as fx  # noqa: E402
from literature import MAT, PY, TRABAJO  # noqa: E402

fx.L_BARRA, fx.B, fx.H, fx.LUZ = 177.8, 25.4, 2.55, 101.6
fx.FUERZA_N = 10.0
CAPA, CAPA_0, LINEA = 0.2125, 0.425, 0.5
PIEL_ABAJO, PIEL_ARRIBA, PAREDES = 2, 3, 2

# EI medido, kN·mm² (flexión en tres puntos, media de las dos caras)
EI_MEDIDO = {0: 63.0, 5: 78.0, 10: 85.0, 15: 87.0, 20: 90.1, 30: 91.0, 50: 99.0, 70: 102.0, 100: 111.9}
CASOS = {f"P{r}": {"patron": "grid", "relleno": r, "EI": ei, "h": 2.55} for r, ei in EI_MEDIDO.items()}
# Viga gruesa (3,825 mm, 17 capas), leída de la figura 7(b) (±5). No hay viga gruesa al 100 %.
EI_GRUESA = {0: 157.0, 5: 198.0, 10: 217.0, 15: 224.0, 20: 226.0, 30: 238.0}
MAT_USADO, SUFIJO = MAT, ""       # --mat los cambia: otro material, otras carpetas y otro JSON
CASOS |= {f"PG{r}": {"patron": "grid", "relleno": r, "EI": ei, "h": 3.825} for r, ei in EI_GRUESA.items()}


def laminar_caso(c, stl, gcode):
    from slice_part import laminar
    r = c["relleno"]
    extra = {
        "layer_height_0": CAPA_0,
        "wall_line_width_0": LINEA, "wall_line_width_x": LINEA, "skin_line_width": LINEA,
        "infill_line_width": LINEA,
        "infill_line_distance": round(LINEA * 100.0 / r * 2, 4) if r > 0 else 0,
        "top_layers": PIEL_ARRIBA, "bottom_layers": PIEL_ABAJO, "initial_bottom_layers": PIEL_ABAJO,
        "material_bed_temperature": 60, "mesh_position_x": 20, "mesh_position_y": 100,
    }
    laminar(stl, gcode, relleno=r, patron="grid", capa=CAPA, perimetros=PAREDES, temp=205, velocidad=60,
            boquilla=0.5, filamento=2.85, cama=280, ajustes_extra=extra)


def correr(clave):
    c = CASOS[clave]
    carpeta = os.path.join(TRABAJO, clave + SUFIJO)
    os.makedirs(carpeta, exist_ok=True)
    fx.H = c["h"]
    stl = os.path.join(TRABAJO, f"beam_porter_{c['h']}.stl")
    region = fx.barra_stl(stl)
    gcode = os.path.join(carpeta, "coupon.gcode")
    laminar_caso(c, stl, gcode)
    cfg = fx.config_caso(clave, c, stl, gcode, carpeta, region)
    t = time.perf_counter()
    with open(os.path.join(carpeta, "log.txt"), "w") as log:
        r = subprocess.run([PY, "analyze.py", "--config", os.path.relpath(cfg, MOTOR), "--mat", MAT_USADO],
                           cwd=MOTOR, stdout=log, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise SystemExit(f"❌ {clave}: the analysis failed (see {carpeta}/log.txt)")
    m = fx.medir(carpeta)
    m["EI_kNmm2"] = fx.LUZ ** 3 * fx.FUERZA_N / (48 * m["delta_mm"]) / 1000
    m["seconds"] = round(time.perf_counter() - t)
    with open(os.path.join(carpeta, "predicted.json"), "w") as f:
        json.dump(m, f, indent=2)
    print(f"   {clave}: EI {m['EI_kNmm2']:.1f} kN·mm² (measured {c['EI']:.1f}), {m['n_tets']:,} tets, {m['seconds']} s")
    return m


def tabla():
    filas = []
    for k, c in CASOS.items():
        ruta = os.path.join(TRABAJO, k + SUFIJO, "predicted.json")
        if os.path.exists(ruta):
            with open(ruta) as f:
                filas.append({"case": k, "infill_pct": c["relleno"], "EI_measured": c["EI"],
                              "EI_pred": json.load(f)["EI_kNmm2"]})
    ref = next((f for f in filas if f["case"] == "P100"), None)
    print(f"\n{'infill':>8} {'EI exp':>8} {'EI pred':>8} {'error':>7}   {'rel exp':>8} {'rel pred':>8}")
    for f in filas:
        f["error_pct"] = 100 * (f["EI_pred"] / f["EI_measured"] - 1)
        if ref:
            f["rel_measured"], f["rel_pred"] = f["EI_measured"] / ref["EI_measured"], f["EI_pred"] / ref["EI_pred"]
        print(f"{f['infill_pct']:>7}% {f['EI_measured']:>8.1f} {f['EI_pred']:>8.1f} {f['error_pct']:>+6.0f}%   "
              + (f"{f['rel_measured']:>8.3f} {f['rel_pred']:>8.3f}" if ref else ""))
    with open(os.path.join(AQUI, f"results_bending_porter{SUFIJO}.json"), "w") as f:
        json.dump({"source": "P19", "span_mm": fx.LUZ, "material": MAT_USADO, "rows": filas}, f, indent=2)
    return filas


def main():
    ap = argparse.ArgumentParser(description="Bending stiffness against Porter et al. (2019)")
    ap.add_argument("--cases", nargs="*", default=list(CASOS))
    ap.add_argument("--table", action="store_true")
    ap.add_argument("--mat", help="another material (e.g. materials/pla_polylite.json, the PLA of the test)")
    args = ap.parse_args()
    if args.mat:
        global MAT_USADO, SUFIJO
        MAT_USADO = args.mat
        SUFIJO = "_" + os.path.splitext(os.path.basename(args.mat))[0]
    if not args.table:
        for k in args.cases:
            print(f"▶ {k}")
            correr(k)
    tabla()


if __name__ == "__main__":
    main()
