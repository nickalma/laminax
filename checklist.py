"""
checklist.py  —  Checklist de entrega (control de calidad antes de mandar el informe)
=======================================================================================
NO vuelve a resolver nada: lee los artefactos que ya generaron prepara_pieza.py +
resuelve.py (+ convergencia.py si lo corriste) y comprueba, de un vistazo, que el caso
está listo para usarse. Pensado para correr SIEMPRE justo antes de
generar/mandar el informe.pdf.

Qué comprueba (cada uno con su PORQUÉ, no solo el número):
  1. Alineación STL<->G-code   -> ¿el material se mapeó sobre la geometría correcta?
  2. Ambigüedad de orientación -> ¿la pieza es simétrica y el giro pudo quedar mal puesto?
  3. Calidad de malla          -> ¿hay tetraedros degenerados que falseen la tensión?
  4. Equilibrio (Newton)       -> ¿la reacción iguala la carga aplicada?
  5. Resultados finitos        -> ¿despl./FoS/VM no son NaN/inf?
  6. Método del solver         -> ¿hizo falta el solver directo (LU)? (vigilar en piezas grandes)
  7. Cargas/anclajes bien definidos -> ¿algún aviso de carga mal definida (caja sin normal)?
  8. Convergencia de malla     -> ¿hay un estudio que demuestre que el resultado no depende
                                   de la malla, y corresponde a ESTE caso?

Salida: PASA / AVISO / FALLA por punto + veredicto final. Código de salida 0 si no hay
ninguna FALLA (los AVISOS no bloquean entrega, pero hay que leerlos).

Uso:  python checklist.py --config config.json
"""
import argparse
import json
import os
import sys

OK, AVISO, FALLA = "✅ PASA ", "⚠️  AVISO", "❌ FALLA"


class Resultado:
    def __init__(self):
        self.items = []     # (estado, texto)

    def add(self, estado, texto):
        self.items.append((estado, texto))

    def hay_fallo(self):
        return any(e == FALLA for e, _ in self.items)


def _cargar(path, obligatorio=True):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="LAMINAX - Checklist de entrega")
    ap.add_argument("--config", default="config.json")
    args = ap.parse_args()

    with open(args.config) as f:
        config = json.load(f)
    report_path = config["archivos"]["output_report"]
    stl_nombre = os.path.basename(config["archivos"]["input_stl"])

    reporte = _cargar(report_path)
    if reporte is None:
        print(f"❌ No existe '{report_path}'. Corre prepara_pieza.py + resuelve.py primero.")
        sys.exit(1)

    # GUARDIA DE IDENTIDAD: varios config*.json comparten la misma ruta de salida
    # (RESULTADOS/reporte_resultados.json es "el caso actual"). Si trabajaste con otra
    # pieza después y no has vuelto a correr resuelve.py para ESTA, el reporte en disco
    # es de OTRA pieza: comprobar todo lo demás contra él sería validar (o entregar) el
    # caso equivocado sin saberlo. Cortar aquí con un mensaje claro.
    pieza_reporte = reporte.get("pieza")
    if pieza_reporte and pieza_reporte != stl_nombre:
        print(f"❌ '{report_path}' es del caso '{pieza_reporte}', NO de '{stl_nombre}' "
              f"(el de este config). Re-corre prepara_pieza.py + resuelve.py para "
              f"--config {args.config} antes de comprobar/entregar.")
        sys.exit(1)
    if not pieza_reporte:
        print(f"⚠️  El reporte no indica de qué pieza es (caché de una versión antigua); "
              f"no puedo verificar que corresponda a '{stl_nombre}'. Re-corre resuelve.py "
              f"para registrar la identidad del caso.")

    R = Resultado()
    modelo = reporte.get("modelo", {})
    res = reporte.get("resultados", {})
    eq = reporte.get("verificacion_equilibrio", {})
    solver = reporte.get("solver", {})
    alertas = reporte.get("alertas", [])

    # 1. Alineación STL<->G-code -------------------------------------------------
    align = modelo.get("alineacion_stl_gcode", {})
    err = align.get("error_medio_mm", None)
    if err is None:
        R.add(AVISO, "Alineación: sin datos (caché de una versión antigua; re-corre prepara_pieza.py).")
    elif err > 2.0:
        R.add(FALLA, f"Alineación STL<->G-code floja ({err:.2f} mm > 2 mm): ¿es la misma pieza? "
                      f"¿escalado o espejo? El material puede estar mal mapeado sobre la geometría.")
    elif err > 1.0:
        R.add(AVISO, f"Alineación STL<->G-code aceptable pero no perfecta ({err:.2f} mm). Revisa "
                      f"el render del caso de carga antes de entregar.")
    else:
        R.add(OK, f"Alineación STL<->G-code buena ({err:.2f} mm).")

    # 2. Ambigüedad de orientación ------------------------------------------------
    if align.get("ambiguedad_simetria"):
        R.add(AVISO, "Orientación AMBIGUA (pieza casi simétrica): varias orientaciones encajan la "
                      "forma igual de bien. VERIFICA en el render que el material (infill/paredes) "
                      "está orientado como en la realidad; si no, fija malla.rotacion_z_deg.")
    else:
        R.add(OK, "Orientación de alineación sin ambigüedad.")

    # 3. Calidad de malla ----------------------------------------------------------
    cal = modelo.get("calidad_malla", {})
    jmin, pct_mala = cal.get("jacobiano_escalado_min"), cal.get("pct_tets_pobres")
    if jmin is None:
        R.add(AVISO, "Calidad de malla: sin datos (caché de una versión antigua; re-corre "
                      "prepara_pieza.py para registrarla).")
    elif jmin < 0:
        R.add(FALLA, f"Calidad de malla: hay tetraedros INVERTIDOS (jacobiano mín {jmin:.2f} < 0). "
                      f"La geometría/material en esa zona no es de fiar.")
    elif pct_mala is not None and pct_mala > 2.0:
        R.add(FALLA, f"Calidad de malla floja: {pct_mala:.1f}% de tets pobres (>2%). Revisa el STL "
                      f"(zonas finas/afiladas) o ajusta objetivo_malla_mm.")
    elif pct_mala is not None and pct_mala > 0.0:
        R.add(AVISO, f"Calidad de malla: {pct_mala:.1f}% de tets pobres (admisible, pero vigila si "
                      f"coinciden con el punto crítico).")
    else:
        R.add(OK, f"Calidad de malla buena (jacobiano mín {jmin:.2f}, sin tets pobres).")

    # 4. Equilibrio (3ª ley de Newton) --------------------------------------------
    err_eq = eq.get("error_relativo_pct")
    if err_eq is None:
        R.add(AVISO, "Equilibrio: sin datos en el reporte.")
    elif err_eq > 1.0 or not eq.get("equilibrio_ok", True):
        R.add(FALLA, f"Equilibrio NO se cumple (reacción difiere {err_eq:.2f}% de la carga aplicada, "
                      f">1%). Indica un problema numérico o de condiciones de contorno: no entregar.")
    else:
        R.add(OK, f"Equilibrio correcto (reacción = carga aplicada, error {err_eq:.2f}%).")

    # 5. Resultados finitos ---------------------------------------------------------
    import math
    claves_num = ["desplazamiento_total_max_mm", "factor_seguridad_minimo",
                  "tension_von_mises_max_MPa", "indice_tsai_wu_maximo"]
    no_finitos = [k for k in claves_num if k in res and not math.isfinite(res[k])]
    if no_finitos:
        R.add(FALLA, f"Resultados con NaN/inf: {', '.join(no_finitos)}. El cálculo no es válido.")
    else:
        R.add(OK, "Resultados (desplazamiento, FoS, tensión) son finitos y con sentido.")

    # 6. Método del solver -----------------------------------------------------------
    metodo = solver.get("metodo", "")
    n_elem = modelo.get("n_elementos", 0)
    if "Directo" in metodo or "LU" in metodo:
        if n_elem > 50000:
            R.add(AVISO, f"El solver iterativo no convergió y se usó LU (directo) en una malla "
                          f"grande ({n_elem:,} elem). Vigila tiempo/memoria si la pieza crece más; "
                          f"considera engrosar la malla o revisar la causa de la divergencia.".replace(",", "."))
        else:
            R.add(AVISO, f"Se usó el solver directo (LU) en vez del iterativo. No es un problema "
                          f"en piezas de este tamaño ({n_elem:,} elem), pero indica que el iterativo "
                          f"divergió: si pasa en piezas más grandes, investígalo.".replace(",", "."))
    else:
        R.add(OK, f"Solver: {metodo or 'iterativo'} convergió sin necesitar el solver directo.")

    # 7. Cargas/anclajes bien definidos (avisos del propio resuelve.py) --------------
    avisos_carga = [a for a in alertas if "CARGA MAL DEFINIDA" in a]
    if avisos_carga:
        for a in avisos_carga:
            R.add(FALLA, a)
    else:
        R.add(OK, "Ninguna carga/anclaje marcado como mal definido.")

    otras_alertas = [a for a in alertas if "CARGA MAL DEFINIDA" not in a]
    for a in otras_alertas:
        R.add(FALLA if a.startswith("CRÍTICO") else AVISO, a)

    # 8. Convergencia de malla --------------------------------------------------------
    conv_path = os.path.join(os.path.dirname(report_path) or ".", "convergencia.json")
    conv = _cargar(conv_path)
    if conv is None:
        R.add(AVISO, "No hay estudio de convergencia para esta pieza. Antes de entregar, corre "
                      "convergencia.py --config " + args.config + " para demostrar que el resultado "
                      "no depende de la malla.")
    elif conv.get("pieza") != stl_nombre:
        R.add(AVISO, f"Hay convergencia.json pero es de OTRA pieza ('{conv.get('pieza')}'). "
                      f"Re-corre convergencia.py para '{stl_nombre}'.")
    else:
        ref = conv.get("referencia_desplazamiento_mm", 0.0)
        despl_actual = res.get("desplazamiento_total_max_mm", 0.0)
        if ref <= 0 or abs(ref - despl_actual) > 0.5 * max(despl_actual, 1e-9):
            R.add(AVISO, f"convergencia.json está DESFASADO respecto al reporte actual "
                          f"(ref {ref:.3f} mm vs reporte {despl_actual:.3f} mm). Re-corre "
                          f"convergencia.py para refrescarlo.")
        else:
            serie = conv.get("serie", [])
            trabajo = serie[len(serie) // 2] if len(serie) >= 2 else (serie[-1] if serie else {})
            err_trab = trabajo.get("error_vs_fina_pct", 999)
            if err_trab > 12.0:
                R.add(FALLA, f"El desplazamiento NO converge con la malla (la de trabajo difiere "
                              f"{err_trab:.1f}% de una mucho más fina, >12%). El resultado no es de "
                              f"fiar: revisa la definición de las cargas/anclajes (puede ser una "
                              f"carga mal definida, ver punto 7) antes de entregar.")
            else:
                R.add(OK, f"Convergencia de malla demostrada (la malla de trabajo difiere solo "
                          f"{err_trab:.1f}% de una mucho más fina).")

    # --- Salida -----------------------------------------------------------------
    print("=" * 78)
    print(f"LAMINAX — Checklist de entrega: {stl_nombre}")
    print("=" * 78)
    for estado, texto in R.items:
        print(f"  {estado}  {texto}")
    print("=" * 78)
    if R.hay_fallo():
        print("VEREDICTO: ❌ NO ENTREGAR todavía — hay puntos en FALLA que hay que resolver.")
        sys.exit(1)
    elif any(e == AVISO for e, _ in R.items):
        print("VEREDICTO: ⚠️  Usable, pero LEE los avisos antes de fiarte del informe.")
    else:
        print("VEREDICTO: ✅ Listo para entregar.")


if __name__ == "__main__":
    main()
