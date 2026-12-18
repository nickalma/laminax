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
        canvas.drawString(28 * mm, h - 14 * mm, "LAMINAX")
        canvas.setFont(I.F_MONO, 7.5); canvas.setFillColor(I.SLATE400)
        canvas.drawRightString(w - 20 * mm, h - 14 * mm, str(meta.get("proyecto") or "")[:80])
        canvas.setStrokeColor(I.LINE_300); canvas.setLineWidth(0.6)
        canvas.line(20 * mm, h - 17.5 * mm, w - 20 * mm, h - 17.5 * mm)
        canvas.line(20 * mm, 14 * mm, w - 20 * mm, 14 * mm)
        canvas.setFont(I.F_BODY, 7.5); canvas.setFillColor(I.SLATE400)
        canvas.drawString(20 * mm, 9 * mm, "LAMINAX · infill optimisation")
        canvas.restoreState()
    return cab_pie


def construir(pdf_path, config, datos):
    E = I.estilos()
    ident = config.get("informe", {})
    fos_obj = datos.get("fos_objetivo", 1.0)
    serie = datos.get("serie", [])
    opt = datos.get("recomendado", datos.get("optimo"))     # el que se recomienda (imprimible)
    minimo = datos.get("minimo", opt)                        # el mínimo estructural
    coinciden = bool(datos.get("coinciden", True))
    suelo_pct = datos.get("suelo_imprimible_pct")
    m_base = datos.get("masa_impresa_g", 0.0)
    pieza = datos.get("pieza", "—")

    def _dens_txt(s):
        return (f"{s['densidad_infill_aprox_pct']:.0f}% (approx.)"
                if s and s.get("densidad_infill_aprox_pct") else
                (f"×{s['escala']:.2f} of the printed infill" if s else "—"))
    def _fos_txt(s):
        return "≥ 15" if (s and s.get("fos_saturado")) else (f"{s['fos']:.2f}" if s else "—")

    def P(t, s="cuerpo"):
        return Paragraph(t, E[s])

    flow = [Spacer(1, 4 * mm),
            Paragraph("OPTIMISATION STUDY", ParagraphStyle(
                "eye", fontName=I.F_MONO, fontSize=8.5, textColor=I.SLATE400, alignment=TA_CENTER)),
            Spacer(1, 2 * mm),
            Paragraph("Infill optimisation", ParagraphStyle(
                "tit", fontName=I.F_TIT, fontSize=20, textColor=I.AZUL, alignment=TA_CENTER, leading=24)),
            Paragraph(f"Part: {pieza} · target: safety factor ≥ {fos_obj:g}",
                      ParagraphStyle("sub", fontName=I.F_BODY, fontSize=10, textColor=I.GRIS,
                                     alignment=TA_CENTER)),
            Spacer(1, 6 * mm),
            P("This study looks for the most efficient infill for the part: the least material "
              "(and so the lowest weight and print time) that keeps the required safety factor "
              f"(≥ {fos_obj:g}). The part is analysed at several infill densities on its real "
              "printed geometry.")]

    # ---- Recomendación (recuadro con acento ámbar) ----
    if opt:
        ahorro = 100.0 * (m_base - opt["masa_g"]) / max(m_base, 1e-9)
        dens_txt = _dens_txt(opt)
        fos_txt = _fos_txt(opt)
        rec = (f"<b>Recommendation.</b> Print the part with an infill density of "
               f"<b>{dens_txt}</b>. It keeps a safety factor of <b>{fos_txt}</b> "
               + (f"(≥ {fos_obj:g}) and reduces the material from <b>{m_base:.1f} g</b> to "
                  f"<b>{opt['masa_g']:.1f} g</b>, <b>{ahorro:.0f}% less</b>." if ahorro >= 0.5 else
                  f"(≥ {fos_obj:g}): the printed infill is already the lightest that meets the target "
                  f"(<b>{opt['masa_g']:.1f} g</b>)."))
        if not coinciden and minimo:
            suelo_str = f"{suelo_pct:g}%" if suelo_pct else "the printable limit"
            rec += (f" Structurally the part would meet the target with less infill "
                    f"(down to {_dens_txt(minimo)}), but below <b>{suelo_str}</b> the infill no "
                    f"longer prints reliably. The limit depends on the infill pattern "
                    f"(about 15% for Grid; 7–8% for Gyroid or Crosshatch).")
        elif suelo_pct:
            rec += (f" This density is above the minimum for reliable printing "
                    f"({suelo_pct:g}%), so it can be printed as is.")
    else:
        rec = (f"<b>Result.</b> No infill density in the range studied meets the safety factor "
               f"≥ {fos_obj:g}. The part needs <b>more</b> infill or a redesign "
               f"(walls, orientation or geometry).")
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
        imp_dens = (f"{datos.get('densidad_impresa_aprox', 0)*100:.0f}% (printed)"
                    if datos.get('densidad_impresa_aprox') else "printed")
        if not coinciden and minimo:
            filas = [
                ["Infill density", imp_dens, _dcol(minimo), _dcol(opt)],
                ["Material mass", f"{m_base:.1f} g", f"{minimo['masa_g']:.1f} g", f"{opt['masa_g']:.1f} g"],
                ["Safety factor", "—", _fos_txt(minimo), _fos_txt(opt)],
            ]
            tabla = I.tabla_datos(filas, [I.ANCHO_UTIL * 0.34, I.ANCHO_UTIL * 0.22,
                                          I.ANCHO_UTIL * 0.22, I.ANCHO_UTIL * 0.22],
                                  ["Quantity", "Printed", "Minimum", "Recommended"], E)
        else:
            filas = [
                ["Infill density", imp_dens, _dcol(opt)],
                ["Material mass", f"{m_base:.1f} g", f"{opt['masa_g']:.1f} g"],
                ["Safety factor", "—", _fos_txt(opt)],
            ]
            tabla = I.tabla_datos(filas, [I.ANCHO_UTIL * 0.40, I.ANCHO_UTIL * 0.30, I.ANCHO_UTIL * 0.30],
                                  ["Quantity", "Printed", "Recommended"], E)
        flow += [Paragraph("Comparison: printed, structural minimum and recommended" if not coinciden
                           else "Comparison: printed and recommended", E["h2"]),
                 tabla, Spacer(1, 5 * mm)]

    # ---- Curva ----
    png = os.path.join(rutas.RESULTADOS, "render", "optimizacion.png")
    if os.path.exists(png):
        flow += [I.imagen(png, ancho_mm=150),
                 Paragraph("Fig. 1 — Safety factor and mass against infill density.",
                           E["fig"] if "fig" in E else E["nota"]),
                 Spacer(1, 5 * mm)]

    # ---- Tabla del barrido ----
    filas = []
    for s in serie:
        fos_c = "≥15" if s.get("fos_saturado") else (f"{s['fos']:.2f}" if s.get("fos") is not None else "no conv.")
        dens = f"{s['densidad_infill_aprox_pct']:.0f}%" if s.get("densidad_infill_aprox_pct") else f"×{s['escala']:.2f}"
        filas.append([f"×{s['escala']:.2f}", dens, f"{s['masa_g']:.1f} g", fos_c,
                      "yes" if s.get("cumple") else "no"])
    flow += [Paragraph("Full sweep", E["h2"]),
             I.tabla_datos(filas, [I.ANCHO_UTIL * 0.18, I.ANCHO_UTIL * 0.22, I.ANCHO_UTIL * 0.22,
                                   I.ANCHO_UTIL * 0.20, I.ANCHO_UTIL * 0.18],
                           ["× printed", "Infill ≈", "Mass", "FoS", "Meets"], E)]

    # ---- Notas de validez + aviso legal ----
    est_nota = ParagraphStyle("legal", parent=E["cuerpo"], fontSize=8, leading=11, textColor=I.GRIS)
    notas = ("<b>Notes.</b> The study compares infill settings on the real geometry of the part; "
             "the recommended setting is confirmed by a full-resolution analysis. Less infill also "
             "means less print time, roughly in proportion to the material. Absolute safety factors "
             "depend on calibrating the material with physical tests; comparisons between settings "
             "hold directly.")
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
    doc.title = f"{ident.get('proyecto') or pieza} — LAMINAX infill optimisation"
    doc.author = ident.get("ingeniero") or "LAMINAX"
    doc.build(flow, onFirstPage=cp, onLaterPages=cp, canvasmaker=I.CanvasNumerado)


def main():
    ap = argparse.ArgumentParser(description="LAMINAX — infill optimisation PDF report")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="MATERIALES/pla_generico.json")   # por consistencia con el pipeline
    args = ap.parse_args()

    with open(os.path.join(AQUI, args.config)) as f:
        config = json.load(f)
    opt_json = os.path.join(rutas.RESULTADOS, "optimizacion.json")
    if not os.path.exists(opt_json):
        raise SystemExit(f"✗ {opt_json} does not exist. Run optimizar.py first.")
    with open(opt_json) as f:
        datos = json.load(f)

    pdf_path = os.path.join(rutas.RESULTADOS, "informe_optimizacion.pdf")
    print("LAMINAX — infill optimisation report")
    construir(pdf_path, config, datos)
    print(f"✓ Report written: {pdf_path}")


if __name__ == "__main__":
    main()
