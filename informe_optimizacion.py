"""
informe_optimizacion.py  —  Informe PDF de OPTIMIZACIÓN de relleno
==================================================================
Informe de la optimización de relleno: envuelve el resultado de optimizar.py
(RESULTADOS/optimizacion.json + render/optimizacion.png) en un PDF profesional con la
marca LAMINAX: recomendación (relleno mínimo que cumple el FoS), antes/después de
material y coste, la curva material↔FoS, la tabla del barrido y las notas de validez.

Es un informe DISTINTO del de validación (informe.py): aquel dice "¿aguanta?"; este dice
"¿cuál es la config más ligera que aún aguanta y cuánto ahorras?".

Uso:  python informe_optimizacion.py --config config_hanger1.json
      (requiere haber corrido antes:  optimizar.py --config ...)
"""
import os
import sys
import json
import argparse

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle,
                                KeepTogether, HRFlowable)
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib import colors

# Reutilizamos TODA la identidad de marca del informe de validación
import informe as I

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import rutas  # noqa: E402


def _coste_material(masa_g, precio_kg):
    return masa_g / 1000.0 * precio_kg


def _cab_pie(meta):
    """Cabecera/pie CLAROS (este informe no tiene portada oscura)."""
    def cab_pie(canvas, doc):
        canvas.saveState()
        w, h = A4
        try:
            canvas.drawImage(I.LOGO_COLOR, 20 * mm, h - 16 * mm, width=6 * mm, height=6 * mm,
                             mask="auto", preserveAspectRatio=True)
        except Exception:
            pass
        canvas.setFont(I.F_TIT, 9); canvas.setFillColor(I.PETROL700)
        canvas.drawString(28 * mm, h - 14 * mm, meta.get("empresa", "LAMINAX"))
        canvas.setFont(I.F_MONO, 7.5); canvas.setFillColor(I.SLATE400)
        canvas.drawRightString(w - 20 * mm, h - 14 * mm,
                               f"{meta.get('referencia', '')} · Rev. {meta.get('revision', '')}")
        canvas.setStrokeColor(I.LINE_300); canvas.setLineWidth(0.6)
        canvas.line(20 * mm, h - 17.5 * mm, w - 20 * mm, h - 17.5 * mm)
        canvas.line(20 * mm, 14 * mm, w - 20 * mm, 14 * mm)
        canvas.setFont(I.F_BODY, 7.5); canvas.setFillColor(I.SLATE400)
        canvas.drawString(20 * mm, 9 * mm, f"{meta.get('empresa', 'LAMINAX')} · optimización de relleno")
        canvas.restoreState()
    return cab_pie


def construir(pdf_path, config, datos):
    E = I.estilos()
    ident = config.get("informe", {})
    fab = config.get("fabricacion", {})
    precio_kg = float(fab.get("precio_filamento_eur_kg", 20.0))
    fos_obj = datos.get("fos_objetivo", 1.0)
    serie = datos.get("serie", [])
    opt = datos.get("recomendado", datos.get("optimo"))     # el que se recomienda (imprimible)
    minimo = datos.get("minimo", opt)                        # el mínimo estructural
    coinciden = bool(datos.get("coinciden", True))
    suelo_pct = datos.get("suelo_imprimible_pct")
    m_base = datos.get("masa_impresa_g", 0.0)
    pieza = datos.get("pieza", "—")

    def _dens_txt(s):
        return (f"{s['densidad_infill_aprox_pct']:.0f}% (aprox)"
                if s and s.get("densidad_infill_aprox_pct") else
                (f"×{s['escala']:.2f} de lo impreso" if s else "—"))
    def _fos_txt(s):
        return "≥ 15" if (s and s.get("fos_saturado")) else (f"{s['fos']:.2f}" if s else "—")

    def P(t, s="cuerpo"):
        return Paragraph(t, E[s])

    flow = [Spacer(1, 4 * mm),
            Paragraph("INGENIERÍA DE OPTIMIZACIÓN", ParagraphStyle(
                "eye", fontName=I.F_MONO, fontSize=8.5, textColor=I.SLATE400, alignment=TA_CENTER)),
            Spacer(1, 2 * mm),
            Paragraph("Optimización de relleno", ParagraphStyle(
                "tit", fontName=I.F_TIT, fontSize=20, textColor=I.AZUL, alignment=TA_CENTER, leading=24)),
            Paragraph(f"Pieza: {pieza} · objetivo: Factor de Seguridad ≥ {fos_obj:g}",
                      ParagraphStyle("sub", fontName=I.F_BODY, fontSize=10, textColor=I.GRIS,
                                     alignment=TA_CENTER)),
            Spacer(1, 6 * mm),
            P("Este estudio determina la configuración de relleno más eficiente para la pieza: la "
              "menor cantidad de material —y por tanto el menor peso, coste y tiempo de impresión— "
              "que mantiene el Factor de Seguridad requerido "
              f"(≥ {fos_obj:g}). Se evalúa el comportamiento mecánico de la pieza a distintas "
              "densidades de relleno sobre su geometría real de fabricación.")]

    # ---- Recomendación (recuadro con acento ámbar) ----
    if opt:
        ahorro = 100.0 * (m_base - opt["masa_g"]) / max(m_base, 1e-9)
        dens_txt = _dens_txt(opt)
        fos_txt = _fos_txt(opt)
        rec = (f"<b>Recomendación.</b> Se recomienda fabricar la pieza con una densidad de relleno "
               f"de <b>{dens_txt}</b>, que mantiene un Factor de Seguridad de <b>{fos_txt}</b> "
               f"(≥ {fos_obj:g}) y reduce el material de <b>{m_base:.1f} g</b> a "
               f"<b>{opt['masa_g']:.1f} g</b>, un <b>ahorro del {ahorro:.0f}%</b>.")
        if not coinciden and minimo:
            suelo_str = f"{suelo_pct:g}%" if suelo_pct else "el umbral de fabricación"
            rec += (f" Estructuralmente la pieza cumpliría el requisito con densidades inferiores "
                    f"(hasta {_dens_txt(minimo)}), pero por debajo de <b>{suelo_str}</b> el relleno "
                    f"deja de garantizar una impresión fiable. El umbral concreto depende del patrón "
                    f"de relleno elegido (Grid en torno al 15%; Gyroid o Crosshatch, 7–8%).")
        elif suelo_pct:
            rec += (f" Esta densidad se sitúa por encima del umbral mínimo de fabricación fiable "
                    f"({suelo_pct:g}%), por lo que es directamente imprimible.")
    else:
        rec = (f"<b>Resultado.</b> Ninguna densidad de relleno del rango estudiado cumple el Factor "
               f"de Seguridad ≥ {fos_obj:g}. La pieza necesita <b>más</b> relleno o un rediseño "
               f"(paredes, orientación o geometría).")
    caja = Table([[Paragraph(rec, ParagraphStyle("rec", parent=E["cuerpo"], fontSize=10.5, leading=15))]],
                 colWidths=[I.ANCHO_UTIL])
    caja.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 1.0, I.AMBER),
                              ("BACKGROUND", (0, 0), (-1, -1), I.PETROL_CL),
                              ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                              ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    flow += [Spacer(1, 2 * mm), caja, Spacer(1, 6 * mm)]

    # ---- Antes / después ----
    if opt:
        def _dcol(s):
            return (f"{s['densidad_infill_aprox_pct']:.0f}%" if s and s.get('densidad_infill_aprox_pct')
                    else (f"×{s['escala']:.2f}" if s else "—"))
        imp_dens = (f"{datos.get('densidad_impresa_aprox', 0)*100:.0f}% (impreso)"
                    if datos.get('densidad_impresa_aprox') else "impreso")
        c_base = _coste_material(m_base, precio_kg)
        c_opt = _coste_material(opt["masa_g"], precio_kg)
        if not coinciden and minimo:
            c_min = _coste_material(minimo["masa_g"], precio_kg)
            filas = [
                ["Densidad de relleno", imp_dens, _dcol(minimo), _dcol(opt)],
                ["Masa de material", f"{m_base:.1f} g", f"{minimo['masa_g']:.1f} g", f"{opt['masa_g']:.1f} g"],
                ["Coste de material", f"{c_base:.2f} €", f"{c_min:.2f} €", f"{c_opt:.2f} €"],
                ["Factor de seguridad", "—", _fos_txt(minimo), _fos_txt(opt)],
            ]
            tabla = I.tabla_datos(filas, [I.ANCHO_UTIL * 0.34, I.ANCHO_UTIL * 0.22,
                                          I.ANCHO_UTIL * 0.22, I.ANCHO_UTIL * 0.22],
                                  ["Magnitud", "Impreso", "Mínimo", "Recomendado"], E)
        else:
            filas = [
                ["Densidad de relleno", imp_dens, _dcol(opt)],
                ["Masa de material", f"{m_base:.1f} g", f"{opt['masa_g']:.1f} g"],
                ["Coste de material", f"{c_base:.2f} €", f"{c_opt:.2f} €"],
                ["Factor de seguridad", "—", _fos_txt(opt)],
            ]
            tabla = I.tabla_datos(filas, [I.ANCHO_UTIL * 0.40, I.ANCHO_UTIL * 0.30, I.ANCHO_UTIL * 0.30],
                                  ["Magnitud", "Impreso", "Recomendado"], E)
        flow += [Paragraph("Comparativa: impreso, mínimo estructural y recomendado" if not coinciden
                           else "Comparativa: impreso y recomendado", E["h2"]),
                 tabla, Spacer(1, 5 * mm)]

    # ---- Curva ----
    png = os.path.join(rutas.RESULTADOS, "render", "optimizacion.png")
    if os.path.exists(png):
        flow += [I.imagen(png, ancho_mm=150),
                 Paragraph("Fig. 1 — Factor de seguridad y masa frente a la densidad de relleno.",
                           E["fig"] if "fig" in E else E["nota"]),
                 Spacer(1, 5 * mm)]

    # ---- Tabla del barrido ----
    filas = []
    for s in serie:
        fos_c = "≥15" if s.get("fos_saturado") else (f"{s['fos']:.2f}" if s.get("fos") is not None else "n/conv")
        dens = f"{s['densidad_infill_aprox_pct']:.0f}%" if s.get("densidad_infill_aprox_pct") else f"×{s['escala']:.2f}"
        filas.append([f"×{s['escala']:.2f}", dens, f"{s['masa_g']:.1f} g", fos_c,
                      "sí" if s.get("cumple") else "no"])
    flow += [Paragraph("Barrido completo", E["h2"]),
             I.tabla_datos(filas, [I.ANCHO_UTIL * 0.18, I.ANCHO_UTIL * 0.22, I.ANCHO_UTIL * 0.22,
                                   I.ANCHO_UTIL * 0.20, I.ANCHO_UTIL * 0.18],
                           ["Rel. impreso", "Relleno≈", "Masa", "FoS", "Cumple"], E)]

    # ---- Notas de validez + aviso legal ----
    est_nota = ParagraphStyle("legal", parent=E["cuerpo"], fontSize=8, leading=11, textColor=I.GRIS)
    notas = ("<b>Consideraciones.</b> El estudio compara configuraciones de relleno sobre la geometría "
             "real de la pieza; la configuración recomendada se confirma mediante un análisis a "
             "resolución completa. Al reducir el relleno disminuye también el tiempo de impresión, de "
             "forma aproximadamente proporcional al material. Los valores absolutos del Factor de "
             "Seguridad están sujetos a la calibración del material con ensayos físicos; las "
             "comparativas entre configuraciones son directamente aplicables.")
    legal = I.AVISO_LEGAL
    for txt in (notas, legal):
        b = Table([[Paragraph(txt, est_nota)]], colWidths=[I.ANCHO_UTIL])
        b.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, I.LINE_300),
                               ("BACKGROUND", (0, 0), (-1, -1), I.GRIS_CL),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
        flow += [Spacer(1, 4 * mm), KeepTogether(b)]

    doc = SimpleDocTemplate(pdf_path, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                            topMargin=22 * mm, bottomMargin=18 * mm)
    cp = _cab_pie(ident)
    doc.build(flow, onFirstPage=cp, onLaterPages=cp, canvasmaker=I.CanvasNumerado)


def main():
    ap = argparse.ArgumentParser(description="LAMINAX — Informe PDF de optimización de relleno")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="MATERIALES/pla_generico.json")   # por consistencia con el pipeline
    args = ap.parse_args()

    with open(os.path.join(AQUI, args.config)) as f:
        config = json.load(f)
    opt_json = os.path.join(rutas.RESULTADOS, "optimizacion.json")
    if not os.path.exists(opt_json):
        raise SystemExit("❌ No existe RESULTADOS/optimizacion.json. Corre antes optimizar.py.")
    with open(opt_json) as f:
        datos = json.load(f)

    pdf_path = os.path.join(rutas.RESULTADOS, "informe_optimizacion.pdf")
    print("📄 LAMINAX — Informe de optimización de relleno")
    construir(pdf_path, config, datos)
    print(f"✅ Informe generado: {pdf_path}")


if __name__ == "__main__":
    main()
