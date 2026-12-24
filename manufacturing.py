"""
manufacturing.py  —  Peso, coste y tiempo de impresión
=====================================================
Parte de fabricación del informe (PASO 3). Filosofía:

  - El dato MÁS fiable de peso y tiempo es el que el propio slicer escribió en el
    G-code (sabe la velocidad, aceleraciones, retracciones reales). Lo leemos de
    sus comentarios (PrusaSlicer/SuperSlicer: '; filament used [g]', '; estimated
    printing time'; Cura: ';TIME:').
  - Si el G-code no los trae, se ESTIMAN del volumen depositado por nuestro parser
    (conservación de volumen: V = (pi/4)d^2 * deltaE) y la densidad del material.
  - El coste se calcula con: material (masa x precio/kg) + máquina (tiempo x coste/h)
    + coste fijo (preparación/post-proceso) y un margen opcional.

Uso como módulo:  from fabricacion import peso_coste_tiempo
Uso suelto:       python manufacturing.py GCODES/viga_impresa.gcode
"""
import re


def _parse_tiempo(texto):
    """Convierte '1h 26m 24s' / '26m 24s' / '49s' a segundos."""
    h = re.search(r"(\d+)\s*h", texto)
    m = re.search(r"(\d+)\s*m", texto)
    s = re.search(r"(\d+)\s*s", texto)
    seg = 0
    if h: seg += int(h.group(1)) * 3600
    if m: seg += int(m.group(1)) * 60
    if s: seg += int(s.group(1))
    return seg if seg > 0 else None


def _fmt_tiempo(seg):
    if not seg:
        return "unknown"
    h, r = divmod(int(seg), 3600)
    m, s = divmod(r, 60)
    return (f"{h} h " if h else "") + f"{m} min {s} s"


def _suma_valores(txt):
    """Suma los números de un campo del slicer. Las impresoras MULTI-MATERIAL (Bambu con AMS,
    Prusa MMU, cualquier multi-extrusor) escriben un valor POR SLOT separado por comas:
        ; filament used [g] = 7.54, 0.00, 0.00, 0.00, 0.00
    Con un solo valor devuelve ese valor; con varios, el total gastado entre todos los slots.
    Devuelve None si no hay ningún número parseable."""
    vals = []
    for trozo in txt.split(","):
        try:
            vals.append(float(trozo.strip()))
        except ValueError:
            pass
    return sum(vals) if vals else None


def leer_metadatos_gcode(gcode_file):
    """Extrae (masa_g, volumen_cm3, tiempo_s) de los comentarios del slicer.
    Devuelve None en los que no encuentre."""
    masa_g = vol_cm3 = tiempo_s = None
    try:
        with open(gcode_file, "r", errors="ignore") as f:
            for line in f:
                l = line.strip()
                low = l.lower()
                if "filament used [g]" in low and "total" not in low:
                    masa_g = _suma_valores(l.split("=")[-1])
                elif "filament used [cm3]" in low:
                    vol_cm3 = _suma_valores(l.split("=")[-1])
                elif "estimated printing time (normal mode)" in low:
                    tiempo_s = _parse_tiempo(l.split("=")[-1])
                elif low.startswith(";time:") and tiempo_s is None:   # Cura: segundos
                    try:
                        tiempo_s = int(float(l.split(":")[-1]))
                    except ValueError:
                        pass
    except FileNotFoundError:
        pass
    return masa_g, vol_cm3, tiempo_s


def peso_coste_tiempo(gcode_file, material_props=None, config=None):
    """Devuelve un dict con masa, volumen, tiempo y desglose de coste.

    Parámetros configurables (config['fabricacion'] o defaults PLA):
      densidad_g_cm3, precio_filamento_eur_kg, coste_maquina_eur_h,
      coste_fijo_eur, margen (0.30 = +30 %).
    """
    material_props = material_props or {}
    fab = (config or {}).get("fabricacion", {})
    densidad = fab.get("densidad_g_cm3",
                       material_props.get("densidad_g_cm3", 1.24))   # PLA típico
    precio_kg = fab.get("precio_filamento_eur_kg", 20.0)
    coste_maquina_h = fab.get("coste_maquina_eur_h", 0.50)           # amortización + luz
    coste_fijo = fab.get("coste_fijo_eur", 0.0)                      # preparación/acabado
    margen = fab.get("margen", 0.0)                                  # beneficio

    masa_g, vol_cm3, tiempo_s = leer_metadatos_gcode(gcode_file)

    fuente = "slicer (G-code comments)"
    if masa_g is None:
        # Respaldo: estimar desde el volumen depositado por nuestro propio parser
        from gcode import read_gcode_path_dense
        pts = read_gcode_path_dense(gcode_file)
        vol_mm3 = float(pts[:, 4].sum()) if (pts is not None and len(pts)) else 0.0
        vol_cm3 = vol_mm3 / 1000.0
        masa_g = vol_cm3 * densidad
        fuente = "estimated (deposited volume)"
    if vol_cm3 is None:
        vol_cm3 = masa_g / densidad

    tiempo_h = (tiempo_s or 0) / 3600.0
    coste_material = (masa_g / 1000.0) * precio_kg
    coste_tiempo = tiempo_h * coste_maquina_h
    subtotal = coste_material + coste_tiempo + coste_fijo
    total = subtotal * (1.0 + margen)

    return {
        "fuente_datos": fuente,
        "masa_g": round(masa_g, 2),
        "volumen_cm3": round(vol_cm3, 2),
        "densidad_g_cm3": densidad,
        "tiempo_s": tiempo_s,
        "tiempo_legible": _fmt_tiempo(tiempo_s),
        "coste": {
            "material_eur": round(coste_material, 2),
            "maquina_eur": round(coste_tiempo, 2),
            "fijo_eur": round(coste_fijo, 2),
            "margen_pct": round(margen * 100, 1),
            "total_eur": round(total, 2),
        },
        "parametros": {
            "precio_filamento_eur_kg": precio_kg,
            "coste_maquina_eur_h": coste_maquina_h,
        },
    }


if __name__ == "__main__":
    import sys, json
    g = sys.argv[1] if len(sys.argv) > 1 else "GCODES/viga_impresa.gcode"
    print(json.dumps(peso_coste_tiempo(g), indent=2, ensure_ascii=False))
