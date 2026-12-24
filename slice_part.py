"""
slice_part.py  —  Laminado (slicing) de un STL a G-code con CuraEngine
====================================================================
Genera con CuraEngine el G-code de un STL (para la validación y los tests, que necesitan
G-codes de ajustes conocidos).

Ajustes FIJADOS a los del resto de ejemplos, para que todos los análisis sean comparables:
boquilla 0.4, capa 0.2, 3 perímetros, 4 top / 4 bottom, relleno 20% Grid, PLA a 210 C.

IMPORTANTE — sin adherencia (adhesion_type=none): un brim/skirt deposita material FUERA
de la pieza; el bbox del G-code se inflaría y el detector de escala STL<->G-code creería
que la pieza se imprimió más grande de lo que es. Nada de faldas.

Uso:
  python slice_part.py --stl STL/web/perfil_1515.stl --out GCODES/perfil_1515.gcode
  python slice_part.py --stl ... --out ... --infill 25 --pattern gyroid
"""
import os
import argparse
import subprocess

AQUI = os.path.dirname(os.path.abspath(__file__))
import sys  # noqa: E402
sys.path.insert(0, AQUI)
from slicers import curaengine, cura_definiciones  # noqa: E402

CURA = curaengine() or ""          # "" si no está: laminar() avisa con un mensaje claro
DEF = cura_definiciones() or ""


# Patrones que recorren la sección más de una vez por "celda": la separación entre líneas
# ha de multiplicarse por ese factor para que la densidad resultante sea la pedida.
# Son los mismos factores que usa la fórmula de infill_line_distance en fdmprinter.def.json.
_PASADAS = {"grid": 2, "tetrahedral": 2, "quarter_cubic": 2,
            "triangles": 3, "trihexagon": 3, "cubic": 3, "cubicsubdiv": 3}


def _dist_relleno(relleno, patron, boquilla):
    """Separación entre líneas de relleno (mm) para la densidad pedida. 0 = sin relleno."""
    if relleno <= 0:
        return 0
    return boquilla * 100.0 / relleno * _PASADAS.get(patron.lower(), 1)


def laminar(stl, out, relleno=20, patron="grid", capa=0.2, perimetros=3,
            temp=210, velocidad=45, boquilla=0.4, filamento=1.75, cama=220, ajustes_extra=None):
    if not CURA or not DEF:
        raise SystemExit("❌ CuraEngine not found. Install Cura or set LAMINAX_CURAENGINE "
                         "(and LAMINAX_CURA_DEFS) — see slicers.py")
    ajustes = {
        # --- máquina (cama real, filamento 1.75; los defaults de Cura son 100x100 y 2.85) ---
        "machine_width": cama, "machine_depth": cama, "machine_height": 250,
        "machine_nozzle_size": boquilla, "material_diameter": filamento,
        "machine_center_is_zero": "false", "machine_gcode_flavor": "RepRap (Marlin/Sprinter)",
        # --- calidad: los MISMOS ajustes en todos los ejemplos ---
        "layer_height": capa, "layer_height_0": capa,
        "wall_line_count": perimetros, "top_layers": 4, "bottom_layers": 4,
        # initial_bottom_layers también es CALCULADO (= bottom_layers) y en modo CLI se queda en su
        # valor por defecto, 6: la base salía con 6 capas macizas en vez de 4.
        "initial_bottom_layers": 4,
        "infill_sparse_density": relleno, "infill_pattern": patron,
        # infill_line_distance es un ajuste CALCULADO en fdmprinter: CuraEngine en modo CLI
        # no reevalúa las fórmulas, así que si solo se pasa infill_sparse_density la densidad
        # NO cambia (100% y 20% salían con el mismo relleno). Hay que darlo ya resuelto.
        "infill_line_distance": _dist_relleno(relleno, patron, boquilla),
        "wall_line_width_0": boquilla, "wall_line_width_x": boquilla,
        "infill_line_width": boquilla, "skin_line_width": boquilla,
        # --- material / velocidad ---
        "material_print_temperature": temp, "material_print_temperature_layer_0": temp,
        "material_bed_temperature": 60, "speed_print": velocidad,
        # --- SIN faldas ni soportes: no queremos material ajeno a la pieza en el G-code ---
        "adhesion_type": "none", "support_enable": "false",
        # --- posición: centrada en la cama ---
        "mesh_position_x": cama / 2 - 40, "mesh_position_y": cama / 2 - 40,
    }
    ajustes.update(ajustes_extra or {})
    # RELLENO AL 100 %: Cura no imprime "relleno al 100 %", convierte la pieza entera en piel
    # (fdmprinter: top_layers = 0 y bottom_layers = 999999 si infill_sparse_density == 100). Es otro
    # ajuste CALCULADO que el modo CLI no evalúa: sin esto salía un interior de relleno en zigzag o en
    # rejilla, con otro flujo y sin solape con las paredes, que no es lo que imprime nadie.
    if float(relleno) >= 100:
        ajustes.update({"top_layers": 0, "bottom_layers": 999999, "initial_bottom_layers": 999999})
    # ORDEN CRÍTICO: CuraEngine aplica cada "-s" al ámbito abierto en ese momento.
    # Si los ajustes van DESPUÉS de "-l", se registran como ajustes de ESA malla y los
    # globales (layer_height, adhesion_type...) se quedan con el valor por defecto de
    # fdmprinter: se laminaba a 0.1 mm y CON falda, sin avisar. Globales primero, luego
    # el extrusor 0 (ahí vive material_diameter: por defecto 2.85, no 1.75), y "-l" al final.
    cmd = [CURA, "slice", "-j", DEF]
    for k, v in ajustes.items():
        cmd += ["-s", f"{k}={v}"]
    cmd += ["-e0", "-s", f"machine_nozzle_size={boquilla}",
            "-s", f"material_diameter={filamento}"]
    cmd += ["-o", out, "-l", stl]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(out):
        raise SystemExit(f"❌ Slicing failed:\n{(r.stderr or r.stdout)[-800:]}")
    # CuraEngine no escribe sus ajustes en el G-code: declarar el patrón y el diámetro de filamento
    # para que el motor los lea (sin el diámetro supone 1,75 mm y con 2,85 lee el 38 % del material).
    with open(out, "r", errors="ignore") as f:
        contenido = f.read()
    with open(out, "w") as f:
        f.write(f"; infill_pattern = {patron}\n; filament_diameter = {filamento}\n" + contenido)
    mb = os.path.getsize(out) / 1e6
    # Resumen de lo que ha salido (para detectar laminados absurdos). CuraEngine en línea de
    # comandos deja en la cabecera valores de relleno (;TIME:6666, "Filament used: 0m"): el tiempo
    # real es el último ;TIME_ELAPSED del final del archivo.
    tiempo = None
    with open(out, "rb") as f:
        f.seek(max(0, os.path.getsize(out) - 20000))
        cola = f.read().decode(errors="ignore")
    for ln in cola.splitlines():
        if ln.startswith(";TIME_ELAPSED:"):
            tiempo = int(float(ln.split(":")[1]))
    print(f"✅ {os.path.basename(out)}  ({mb:.1f} MB"
          + (f", about {tiempo // 3600}h{tiempo % 3600 // 60:02d}m to print" if tiempo else "") + ")")
    return out


def main():
    ap = argparse.ArgumentParser(description="LAMINAX — slice an STL into G-code (CuraEngine)")
    ap.add_argument("--stl", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--infill", dest="relleno", metavar="PCT", type=float, default=20)
    ap.add_argument("--pattern", dest="patron", metavar="PATTERN", default="grid")
    ap.add_argument("--layer", dest="capa", metavar="MM", type=float, default=0.2)
    ap.add_argument("--walls", dest="perimetros", metavar="N", type=int, default=3)
    args = ap.parse_args()
    stl = args.stl if os.path.isabs(args.stl) else os.path.join(AQUI, args.stl)
    out = args.out if os.path.isabs(args.out) else os.path.join(AQUI, args.out)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    laminar(stl, out, relleno=args.relleno, patron=args.patron,
            capa=args.capa, perimetros=args.perimetros)


if __name__ == "__main__":
    main()
