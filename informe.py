"""
informe.py  —  PASO 3 del pipeline LAMINAX
==========================================
Informe de ingeniería en PDF: portada con control documental, resumen ejecutivo,
alcance, descripción, caso de carga (figura), malla (con imagen), resultados con
varias vistas y GRÁFICAS (distribución de tensión, curva carga–desplazamiento),
reacciones, evaluación de seguridad frente a un criterio de aceptación, fabricación,
limitaciones, conclusiones y anexos (incl. método numérico y control de calidad).

Tipografía: Georgia (cuerpo) + Trebuchet MS (títulos). Paginación "X de Y".

Uso:  python informe.py --config config.json --mat MATERIALES/pla.json
"""
import os
import json
import argparse
import datetime

import numpy as np
import pyvista as pv
from PIL import Image as PILImage, ImageChops

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, Image, PageBreak, KeepTogether, HRFlowable,
                                BaseDocTemplate, PageTemplate, Frame)
from reportlab.platypus.tableofcontents import TableOfContents
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfgen import canvas

from fabricacion import peso_coste_tiempo

pv.OFF_SCREEN = True

AQUI = os.path.dirname(os.path.abspath(__file__))
FUENTES = os.path.join(AQUI, "recursos", "fuentes")
LOGO_COLOR = os.path.join(AQUI, "recursos", "logo_color.png")
LOGO_WHITE = os.path.join(AQUI, "recursos", "logo_white.png")
LOGO_DARK = os.path.join(AQUI, "recursos", "logo_dark.png")   # láminas blancas + acento ámbar

# Paleta de marca LAMINAX (Petrol / Signal Amber / Slate / Line)
PETROL900 = colors.HexColor("#062A30")   # secciones oscuras, portada, pie
PETROL700 = colors.HexColor("#0E454E")   # PRIMARIO: títulos, cabeceras
PETROL500 = colors.HexColor("#1A6E78")   # secundario, líneas de datos
AMBER = colors.HexColor("#EA9A33")        # ACENTO: valores clave, alertas (~10%)
INK = colors.HexColor("#0E1518")          # texto sobre fondo claro
SLATE600 = colors.HexColor("#475158")     # texto secundario
SLATE400 = colors.HexColor("#7E8990")     # captions, labels mono
LINE_300 = colors.HexColor("#D5DBDD")     # hairlines, reglas de tabla
PAPER = colors.HexColor("#FBFCFC")
PETROL_CL = colors.HexColor("#E4EAEA")    # tinte claro para resaltes/cebra

# Alias que usa el resto del archivo, mapeados a la marca
AZUL, AZUL_MED, AZUL_CL = PETROL700, PETROL500, PETROL_CL
GRIS, GRIS_CL = SLATE600, colors.HexColor("#F0F2F2")
VERDE, ROJO, AMBAR, LINEA = PETROL500, colors.HexColor("#C0473A"), AMBER, LINE_300
ANCHO_UTIL = A4[0] - 40 * mm
COL_GRIS = "#C9D3D6"

# Colores hex planos para matplotlib (líneas de datos petrol, acentos ámbar/rojo)
H_AZUL, H_VERDE, H_ROJO, H_AMBAR = "#1A6E78", "#1A6E78", "#C0473A", "#EA9A33"


# =============================================================================
# 0. TIPOGRAFÍA — IBM Plex Sans (texto/títulos) + IBM Plex Mono (números/datos)
# =============================================================================
# Aviso legal común a todos los informes. LAMINAX es software libre sin garantía (MIT): el informe no
# puede parecer una certificación ni el trabajo de una empresa que responda del resultado.
AVISO_LEGAL = ("<b>Aviso legal.</b> Informe generado automáticamente con LAMINAX, software libre (licencia "
               "MIT) que se distribuye «tal cual», sin garantía de ningún tipo. Los resultados son "
               "estimaciones de un modelo numérico a partir de la geometría, el G-code y el material que "
               "indicó quien hizo el análisis; no son una certificación ni sustituyen a los ensayos. Antes "
               "de usar la pieza donde su fallo pueda causar daños a personas o bienes, un técnico "
               "competente debe revisar el análisis y validarlo con ensayos. Los autores de LAMINAX no "
               "responden de los daños derivados de su uso.")

def registrar_fuentes():
    """Fuentes de marca: IBM Plex Sans para texto y títulos, IBM Plex Mono para TODO
    número (MPa, mm, FoS, tablas de resultados). Si fallan, Helvetica/Courier."""
    try:
        for nm, f in [("PlexSans", "IBMPlexSans-Regular"), ("PlexSans-Md", "IBMPlexSans-Medium"),
                      ("PlexSans-Sb", "IBMPlexSans-SemiBold"), ("PlexSans-Bd", "IBMPlexSans-Bold"),
                      ("PlexMono", "IBMPlexMono-Regular"), ("PlexMono-Md", "IBMPlexMono-Medium"),
                      ("PlexMono-Bd", "IBMPlexMono-Bold")]:
            pdfmetrics.registerFont(TTFont(nm, os.path.join(FUENTES, f + ".ttf")))
        registerFontFamily("PlexSans", normal="PlexSans", bold="PlexSans-Sb",
                           italic="PlexSans", boldItalic="PlexSans-Sb")
        registerFontFamily("PlexMono", normal="PlexMono", bold="PlexMono-Bd")
        return "PlexSans", "PlexSans-Sb", "PlexSans-Sb", "PlexSans-Md", "PlexMono", "PlexMono-Md"
    except Exception:
        return ("Helvetica", "Helvetica-Bold", "Helvetica-Bold", "Helvetica",
                "Courier", "Courier-Bold")


F_BODY, F_BODY_B, F_TIT, F_TITN, F_MONO, F_MONO_B = registrar_fuentes()


def _recortar(png, borde=14):
    try:
        im = PILImage.open(png)
        if im.mode == "RGBA":                         # transparente: recortar por alfa
            bbox = im.split()[-1].getbbox()
        else:
            im = im.convert("RGB")
            bbox = ImageChops.difference(im, PILImage.new("RGB", im.size, (255, 255, 255))).getbbox()
        if bbox:
            l, t, r, b = bbox
            im.crop((max(0, l - borde), max(0, t - borde),
                     min(im.width, r + borde), min(im.height, b + borde))).save(png)
    except Exception:
        pass


# =============================================================================
# 1. RENDERIZADO 3D
# =============================================================================
def _factor_warp(grid):
    diag = float(np.linalg.norm(np.ptp(grid.points, axis=0)))
    u = grid.point_data.get("Desplazamiento_mm")
    dmax = float(np.linalg.norm(u, axis=1).max()) if u is not None else 0.0
    return 0.0 if dmax < 1e-12 else 0.08 * diag / dmax


def _vista(pl, vista):
    {"iso": pl.view_isometric, "top": pl.view_xy,
     "front": pl.view_xz, "side": pl.view_yz}.get(vista, pl.view_isometric)()


def _plot(grid, escalares, titulo, png, cmap, deformar=False, clim=None,
          vista="iso", foco=None, zoom=1.0, marcador=None):
    g = grid.warp_by_vector("Desplazamiento_mm", factor=_factor_warp(grid)) \
        if (deformar and _factor_warp(grid)) else grid
    pl = pv.Plotter(off_screen=True, window_size=[1280, 860])
    pl.set_background("white")
    pl.add_mesh(g, scalars=escalares, cmap=cmap, clim=clim, show_edges=False,
                smooth_shading=True, nan_color="lightgray",
                scalar_bar_args=dict(title=titulo, color="black", title_font_size=22,
                                     label_font_size=17, n_labels=5, vertical=True,
                                     position_x=0.86, position_y=0.12, height=0.74))
    if marcador is not None:
        r = 0.035 * float(np.linalg.norm(np.ptp(grid.points, axis=0)))
        pl.add_mesh(pv.Sphere(radius=r, center=marcador), color="#e60000")
    pl.add_axes(color="black")
    _vista(pl, vista)
    if foco is not None:
        pl.set_focus(list(map(float, foco)))
    pl.camera.zoom(zoom)
    pl.screenshot(png)
    pl.close()
    _recortar(png)
    return png


def _plano_cara(cara, b):
    if not cara:
        return None
    xmn, xmx, ymn, ymx, zmn, zmx = b
    cx, cy, cz = (xmn + xmx) / 2, (ymn + ymx) / 2, (zmn + zmx) / 2
    M = {"X_min": ((xmn, cy, cz), 0), "X_max": ((xmx, cy, cz), 0),
         "Y_min": ((cx, ymn, cz), 1), "Y_max": ((cx, ymx, cz), 1),
         "Z_min": ((cx, cy, zmn), 2), "Z_max": ((cx, cy, zmx), 2)}
    return M.get(cara)


_DIRS_NORMAL = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0),
                "-Y": (0, -1, 0), "+Z": (0, 0, 1), "-Z": (0, 0, -1)}


def _region_mask(cond, centers, b, diag, normales=None):
    """Máscara de celdas de SUPERFICIE dentro de la región de una condición de contorno:
    una caja (coords = 2 esquinas) o una cara (X_min..Z_max). Trabaja sobre la superficie
    para colorear/poner flechas sin z-fighting (el método antiguo moteaba con tets de volumen).
    Si la condición tiene 'normal' (p.ej. '+Y') y se pasan las normales de celda, se queda
    SOLO con la cara que mira en esa dirección (igual que el solver: el suelo de la cuna)."""
    if cond.get("tipo") == "region":
        from regiones import MarcoSTL, en_region
        return en_region(cond["triangulos"], cond["stl"], MarcoSTL.desde_dict(cond["marco_stl"]), centers, normales)
    if cond.get("tipo") == "caja" and cond.get("coords"):
        c = cond["coords"]
        xlo, xhi = sorted(c[0:2]); ylo, yhi = sorted(c[2:4]); zlo, zhi = sorted(c[4:6])
        m = ((centers[:, 0] >= xlo) & (centers[:, 0] <= xhi) &
             (centers[:, 1] >= ylo) & (centers[:, 1] <= yhi) &
             (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi))
    else:
        info = _plano_cara(cond.get("cara"), b)
        if info:
            pt, ax = info
            m = np.abs(centers[:, ax] - pt[ax]) < max(2.0, 0.012 * diag)   # solo la cara
        else:
            return np.zeros(len(centers), dtype=bool)
    nrm = cond.get("normal")
    if nrm and normales is not None:
        clave = nrm.strip().upper().replace(" ", "")
        if clave in _DIRS_NORMAL:
            d = np.array(_DIRS_NORMAL[clave], dtype=float)
            m = m & (normales @ d > 0.5)
    return m


def _loc(cond):
    """Descripción corta de DÓNDE se aplica una condición (para la tabla del caso de carga)."""
    if cond.get("cara"):
        return cond["cara"]
    if cond.get("tipo") == "region":
        return "caras seleccionadas"
    if cond.get("tipo") == "caja" and cond.get("coords"):
        c = cond["coords"]
        cara_n = f", cara {cond['normal']}" if cond.get("normal") else ""
        return (f"caja X[{min(c[0],c[1]):.0f},{max(c[0],c[1]):.0f}] "
                f"Y[{min(c[2],c[3]):.0f},{max(c[2],c[3]):.0f}] "
                f"Z[{min(c[4],c[5]):.0f},{max(c[4],c[5]):.0f}]{cara_n}")
    if cond.get("tipo") == "cilindro":
        return "cilindro (tornillo)"
    return cond.get("tipo") or "—"


def _render_setup(grid, anclajes, fuerzas, png):
    b = grid.bounds
    diag = float(np.linalg.norm(np.ptp(grid.points, axis=0)))
    surf = grid.extract_surface(algorithm="dataset_surface")   # SUPERFICIE (sin moteado)
    surf = surf.compute_normals(cell_normals=True, point_normals=False,
                                auto_orient_normals=True)
    cnrm = np.asarray(surf.cell_data["Normals"])
    sc = surf.cell_centers().points
    rng = np.random.default_rng(0)
    pl = pv.Plotter(off_screen=True, window_size=[1280, 860])
    pl.set_background("white")

    # Cámara: de las 8 esquinas isométricas, la que más deja ver las caras con apoyos y cargas.
    area = np.asarray(surf.compute_cell_sizes(length=False, volume=False).cell_data["Area"])
    marcadas = np.zeros(len(sc), dtype=bool)
    for cond in list(anclajes) + list(fuerzas):
        marcadas |= _region_mask(cond, sc, b, diag, cnrm)
    esquinas = np.array([[x, y, z] for x in (1, -1) for y in (1, -1) for z in (1, -1)], dtype=float) / np.sqrt(3.0)
    # Mirar desde arriba es más natural: solo se mira desde abajo si ahí se ve bastante más
    vista = esquinas[int(np.argmax([(area[marcadas] * np.maximum(cnrm[marcadas] @ e, 0)).sum()
                                    * (1.25 if e[2] > 0 else 1.0) for e in esquinas]))]
    # El resto de la pieza, sin las caras marcadas: dos superficies en el mismo plano motean la imagen
    pl.add_mesh(surf.extract_cells(np.where(~marcadas)[0]) if marcadas.any() else surf,
                color=COL_GRIS, show_edges=False, smooth_shading=True)

    # Anclajes: colorear en azul las caras de superficie de la zona empotrada (limpio)
    for a in anclajes:
        m = _region_mask(a, sc, b, diag, cnrm)
        if m.any():
            pl.add_mesh(surf.extract_cells(np.where(m)[0]), color="#2c6fbb")

    # Fuerzas: la zona cargada se PINTA (rojo claro) + flechitas pequeñas repartidas en su
    # dirección (carga distribuida). Tamaño de flecha ~ separación entre puntos, para que NO
    # se solapen (antes eran enormes y se veían fatal).
    for f in fuerzas:
        vec = np.array(f["vector_N"], dtype=float)
        if np.linalg.norm(vec) < 1e-9:
            continue
        d = vec / np.linalg.norm(vec)
        m = _region_mask(f, sc, b, diag, cnrm)
        if m.any():
            pl.add_mesh(surf.extract_cells(np.where(m)[0]), color="#e7a08f")  # zona cargada
            pts = sc[m]
        else:
            pts = np.array([grid.center])
        if len(pts) > 3:                         # flecha ~ separación media entre puntos
            ext = float(np.linalg.norm(np.ptp(pts, axis=0)))
            L = float(np.clip(1.3 * ext / np.sqrt(len(pts)), 0.015 * diag, 0.05 * diag))
        else:
            L = 0.04 * diag
        if len(pts) > 45:
            pts = pts[rng.choice(len(pts), 45, replace=False)]
        # Empujar: la flecha llega a la cara. Tirar: sale de ella (si no, quedaría dentro de la pieza).
        tira = m.any() and float((cnrm[m] * area[m, None]).sum(axis=0) @ d) > 0
        for q in pts:
            arr = pv.Arrow(start=np.asarray(q) - (0.0 if tira else L) * d, direction=d, scale=L,
                           tip_length=0.3, tip_radius=0.11, shaft_radius=0.04)
            pl.add_mesh(arr, color="#c0473a")
    pl.add_axes(color="black")
    centro = np.array(grid.center)
    pl.camera_position = [tuple(centro + vista * 2.5 * diag), tuple(centro), (0, 0, 1)]
    pl.reset_camera()
    pl.camera.zoom(1.05)
    pl.screenshot(png)
    pl.close()
    _recortar(png)
    return png


def _render_malla(grid, png):
    pl = pv.Plotter(off_screen=True, window_size=[1280, 860])
    pl.set_background("white")
    pl.add_mesh(grid, color="#cdd8e2", show_edges=True, edge_color="#33475b",
                line_width=0.6, smooth_shading=False)
    pl.add_axes(color="black")
    pl.view_isometric()
    pl.camera.zoom(1.1)
    pl.screenshot(png)
    pl.close()
    _recortar(png)
    return png


def renderizar(grid, out_dir, crit=None, anclajes=None, fuerzas=None):
    od, p = out_dir, {}
    # Hero portada (fondo TRANSPARENTE para flotar sobre la portada oscura Petrol 900)
    pl = pv.Plotter(off_screen=True, window_size=[1400, 900])
    pl.add_mesh(grid, color="#AEC2D0", smooth_shading=True)
    pl.view_isometric(); pl.camera.zoom(1.25)
    p["portada"] = os.path.join(od, "render_portada.png")
    pl.screenshot(p["portada"], transparent_background=True); pl.close(); _recortar(p["portada"])
    # Malla
    try:
        p["malla"] = _render_malla(grid, os.path.join(od, "render_malla.png"))
    except Exception as e:
        print(f"      (aviso: malla no renderizada: {e})")
    # Setup
    try:
        p["setup"] = _render_setup(grid, anclajes or [], fuerzas or [],
                                   os.path.join(od, "render_setup.png"))
    except Exception as e:
        print(f"      (aviso: caso de carga no renderizado: {e})")
    if "Desplazamiento_mm" in grid.point_data:
        grid.point_data["|Desplazamiento| (mm)"] = np.linalg.norm(
            grid.point_data["Desplazamiento_mm"], axis=1)
        p["desp_iso"] = _plot(grid, "|Desplazamiento| (mm)", "Despl. (mm)",
                              os.path.join(od, "render_desp_iso.png"), "viridis", True, vista="iso", zoom=1.15)
        p["desp_top"] = _plot(grid, "|Desplazamiento| (mm)", "Despl. (mm)",
                              os.path.join(od, "render_desp_top.png"), "viridis", True, vista="top", zoom=1.05)

    # Para tensión/fallo: interpolamos celda->nodo SOLO para visualizar (suaviza el
    # facetado de los datos DG0, igual que el desplazamiento). Los valores numéricos
    # del reporte se calculan aparte sobre el dato por celda; esto es estética.
    grid_pt = grid.cell_data_to_point_data()

    # Escala de color RECORTADA al percentil 99 (sobre el dato por celda). Sin esto, un
    # único pico local satura toda la escala y se ve "todo del mismo color"; con el
    # recorte se aprecian las concentraciones reales en apoyos/transiciones.
    def _clim99(nombre):
        cd = grid.cell_data.get(nombre)
        if cd is None or len(cd) == 0:
            return None
        hi = float(np.percentile(cd, 99))
        return [0.0, hi] if hi > 1e-9 else None

    if "Von_Mises_MPa" in grid_pt.point_data:
        vm_clim = _clim99("Von_Mises_MPa")
        p["vm_iso"] = _plot(grid_pt, "Von_Mises_MPa", "Von Mises (MPa)",
                            os.path.join(od, "render_vm_iso.png"), "plasma", True, clim=vm_clim, vista="iso", zoom=1.15)
        p["vm_top"] = _plot(grid_pt, "Von_Mises_MPa", "Von Mises (MPa)",
                            os.path.join(od, "render_vm_top.png"), "plasma", True, clim=vm_clim, vista="top", zoom=1.05)
    if "Tsai_Wu" in grid_pt.point_data:
        tw_clim = _clim99("Tsai_Wu")
        p["tw_iso"] = _plot(grid_pt, "Tsai_Wu", "Tsai-Wu", os.path.join(od, "render_tw_iso.png"),
                            "RdYlGn_r", True, clim=tw_clim, vista="iso", zoom=1.15)
        p["tw_top"] = _plot(grid_pt, "Tsai_Wu", "Tsai-Wu", os.path.join(od, "render_tw_top.png"),
                            "RdYlGn_r", True, clim=tw_clim, vista="top", zoom=1.05)
        if crit is not None:
            p["tw_det"] = _plot(grid_pt, "Tsai_Wu", "Tsai-Wu (detalle)",
                                os.path.join(od, "render_tw_det.png"), "RdYlGn_r", True,
                                clim=tw_clim, foco=crit, zoom=2.6, marcador=crit)
    return p


# =============================================================================
# 2. GRÁFICAS (matplotlib)
# =============================================================================
def grafica_histograma(grid, png, vm_p99, vm_max):
    vm = grid.cell_data.get("Von_Mises_MPa")
    if vm is None:
        return None
    try:
        vol = np.abs(grid.compute_cell_sizes(length=False, area=False,
                                             volume=True).cell_data["Volume"])
    except Exception:
        vol = np.ones(len(vm))
    w = vol / vol.sum() * 100.0
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=150)
    ax.hist(vm, bins=30, weights=w, color=H_AZUL, edgecolor="white", linewidth=0.5)
    ax.axvline(vm_p99, color=H_AMBAR, ls="--", lw=1.6, label=f"p99 = {vm_p99:.1f} MPa")
    ax.axvline(vm_max, color=H_ROJO, ls="--", lw=1.6, label=f"máx = {vm_max:.1f} MPa")
    ax.set_xlabel("Tensión de Von Mises (MPa)")
    ax.set_ylabel("% del volumen")
    ax.set_title("Distribución del volumen de la pieza por nivel de tensión")
    ax.legend(frameon=False, fontsize=9)
    ax.grid(alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(png); plt.close(fig)
    return png


def grafica_convergencia(serie, png):
    n = [s["n_elementos"] for s in serie]
    d = [s["desplazamiento_mm"] for s in serie]
    fig, ax = plt.subplots(figsize=(7.2, 3.0), dpi=150)
    ax.plot(n, d, "o-", color=H_AZUL, lw=2, ms=8)
    ax.set_xscale("log")
    ax.set_xlabel("Número de elementos (escala logarítmica)")
    ax.set_ylabel("Desplazamiento máximo (mm)")
    ax.set_title("Convergencia de malla (respuesta global)")
    ax.grid(alpha=0.25, which="both")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(png); plt.close(fig)
    return png


def grafica_carga_despl(png, d_max, F_app, fos):
    d_rot, F_rot = d_max * fos, F_app * fos
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=150)
    xmax = max(d_rot, d_max) * 1.15
    ax.plot([0, d_rot], [0, F_rot], color=H_AZUL, lw=2, label="Respuesta elástica")
    ax.scatter([d_max], [F_app], color=H_VERDE, zorder=5, s=45)
    ax.annotate(f"Servicio\n{F_app:.0f} N", (d_max, F_app), textcoords="offset points",
                xytext=(8, -18), fontsize=9, color=H_VERDE)
    ax.scatter([d_rot], [F_rot], color=H_ROJO, zorder=5, s=45)
    ax.annotate(f"Rotura estimada\n{F_rot:.0f} N", (d_rot, F_rot), textcoords="offset points",
                xytext=(-20, 8), fontsize=9, color=H_ROJO)
    ax.set_xlim(0, xmax); ax.set_ylim(0, F_rot * 1.15)
    ax.set_xlabel("Desplazamiento del punto de carga (mm)")
    ax.set_ylabel("Carga aplicada (N)")
    ax.set_title("Curva carga–desplazamiento (modelo elástico-lineal)")
    ax.grid(alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(png); plt.close(fig)
    return png


# =============================================================================
# 3. MAQUETACIÓN
# =============================================================================
def estilos():
    ss = getSampleStyleSheet()
    E = {}
    E["cover_tit"] = ParagraphStyle("ct", parent=ss["Title"], fontName=F_TIT, fontSize=24,
                                    textColor=AZUL, alignment=TA_CENTER, leading=28, spaceAfter=4)
    E["cover_sub"] = ParagraphStyle("cs", parent=ss["BodyText"], fontName=F_BODY, fontSize=11,
                                    textColor=GRIS, alignment=TA_CENTER, leading=15)
    E["h1"] = ParagraphStyle("h1", parent=ss["Heading1"], fontName=F_TIT, fontSize=14,
                             textColor=AZUL, spaceBefore=12, spaceAfter=6, leading=17)
    E["h2"] = ParagraphStyle("h2", parent=ss["Heading2"], fontName=F_TIT, fontSize=11,
                             textColor=GRIS, spaceBefore=8, spaceAfter=3)
    E["cuerpo"] = ParagraphStyle("c", parent=ss["BodyText"], fontName=F_BODY, fontSize=10,
                                 leading=15, alignment=TA_JUSTIFY, spaceAfter=6, textColor=INK)
    E["nota"] = ParagraphStyle("n", parent=ss["BodyText"], fontName=F_BODY, fontSize=8,
                               leading=11, textColor=SLATE400, alignment=TA_CENTER)
    E["fig"] = ParagraphStyle("fig", parent=ss["BodyText"], fontName=F_MONO, fontSize=7.5,
                              leading=11, textColor=SLATE400, alignment=TA_CENTER)
    E["cel"] = ParagraphStyle("cel", parent=ss["BodyText"], fontName=F_BODY, fontSize=9,
                              leading=12, textColor=INK)
    E["celb"] = ParagraphStyle("celb", parent=ss["BodyText"], fontName=F_BODY_B, fontSize=9,
                               leading=12, textColor=INK)
    E["celh"] = ParagraphStyle("celh", parent=ss["BodyText"], fontName=F_TIT, fontSize=9,
                               leading=12, textColor=colors.white)
    # Estilos MONO para números/datos (directriz de marca: todo número en IBM Plex Mono)
    E["celm"] = ParagraphStyle("celm", parent=ss["BodyText"], fontName=F_MONO, fontSize=8.5,
                               leading=12, textColor=INK)
    E["celm_b"] = ParagraphStyle("celmb", parent=ss["BodyText"], fontName=F_MONO_B, fontSize=8.5,
                                 leading=12, textColor=INK)
    return E


def tabla_datos(filas, anchos, cabecera, est):
    # Cabecera en sans; 1ª columna (etiquetas) sans, resto (valores/números) en MONO.
    data = [[Paragraph(c, est["celh"]) for c in cabecera]]
    for fila in filas:
        data.append([Paragraph(str(c), est["cel"] if j == 0 else est["celm"])
                     for j, c in enumerate(fila)])
    t = Table(data, colWidths=anchos)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("BACKGROUND", (0, 0), (-1, 0), AZUL),
                           ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, GRIS_CL]),
                           ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA),
                           ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                           ("LEFTPADDING", (0, 0), (-1, -1), 7)]))
    return t


def tabla_kv(filas, est, ancho=ANCHO_UTIL, resaltar=None):
    # Etiqueta en sans, valor en MONO (los valores son números/unidades).
    data = [[Paragraph(k, est["cel"]), Paragraph(str(v), est["celm_b"])] for k, v in filas]
    t = Table(data, colWidths=[ancho * 0.5, ancho * 0.5])
    estilo = [("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("ROWBACKGROUNDS", (0, 0), (-1, -1), [colors.white, GRIS_CL]),
              ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINEA),
              ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
              ("LEFTPADDING", (0, 0), (-1, -1), 7)]
    if resaltar is not None:   # fila de valor clave: acento ámbar de marca
        estilo += [("BACKGROUND", (0, resaltar), (-1, resaltar), PETROL_CL),
                   ("LINEABOVE", (0, resaltar), (-1, resaltar), 1.0, AMBER)]
    t.setStyle(TableStyle(estilo))
    return t


def imagen(path, ancho_mm=165):
    if not path or not os.path.exists(path):
        return Spacer(1, 1)
    img = Image(path)
    ratio = img.imageHeight / img.imageWidth
    img.drawWidth = ancho_mm * mm
    img.drawHeight = ancho_mm * mm * ratio
    return img


def dos_vistas(p1, p2, ancho_cada=82):
    t = Table([[imagen(p1, ancho_cada), imagen(p2, ancho_cada)]],
              colWidths=[ANCHO_UTIL / 2, ANCHO_UTIL / 2])
    t.setStyle(TableStyle([("ALIGN", (0, 0), (-1, -1), "CENTER"),
                           ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    return t


def _hazte_cab_pie(meta):
    def cab_pie(canvas, doc):
        canvas.saveState()
        w, h = A4
        if doc.page == 1:                       # PORTADA clara: fondo Paper + rejilla tenue
            canvas.setFillColor(colors.HexColor("#FBFCFC"))
            canvas.rect(0, 0, w, h, fill=1, stroke=0)
            # Rejilla técnica tenue (elemento firma de la marca: "instrumento de medida").
            canvas.saveState()
            canvas.setStrokeColor(colors.HexColor("#EAEEEE")); canvas.setLineWidth(0.3)
            paso = 14 * mm
            x = 20 * mm
            while x <= w - 20 * mm + 0.1:
                canvas.line(x, 16 * mm, x, h - 16 * mm); x += paso
            y = 16 * mm
            while y <= h - 16 * mm + 0.1:
                canvas.line(20 * mm, y, w - 20 * mm, y); y += paso
            canvas.restoreState()
            canvas.setStrokeColor(LINE_300); canvas.setLineWidth(0.6)
            canvas.line(20 * mm, 14 * mm, w - 20 * mm, 14 * mm)
            canvas.setFont(F_MONO, 7); canvas.setFillColor(SLATE400)
            canvas.drawString(20 * mm, 9 * mm,
                              f"{meta['empresa'].upper()}  ·  FEM ORTÓTROPO PARA FDM")
            canvas.drawRightString(w - 20 * mm, 9 * mm,
                                   f"{meta['referencia']} · REV {meta['revision']}")
            canvas.restoreState()
            return
        if doc.page > 1:
            try:
                canvas.drawImage(LOGO_COLOR, 20 * mm, h - 16 * mm, width=6 * mm, height=6 * mm,
                                 mask="auto", preserveAspectRatio=True)
            except Exception:
                pass
            canvas.setFont(F_TIT, 9); canvas.setFillColor(PETROL700)
            canvas.drawString(28 * mm, h - 14 * mm, meta["empresa"])
            canvas.setFont(F_MONO, 7.5); canvas.setFillColor(SLATE400)
            canvas.drawRightString(w - 20 * mm, h - 14 * mm,
                                   f"{meta['referencia']} · Rev. {meta['revision']}")
            canvas.setStrokeColor(LINE_300); canvas.setLineWidth(0.6)
            canvas.line(20 * mm, h - 17.5 * mm, w - 20 * mm, h - 17.5 * mm)
        canvas.setStrokeColor(LINE_300); canvas.setLineWidth(0.6)
        canvas.line(20 * mm, 14 * mm, w - 20 * mm, 14 * mm)
        canvas.setFont(F_BODY, 7.5); canvas.setFillColor(SLATE400)
        canvas.drawString(20 * mm, 9 * mm,
                          f"{meta['empresa']} · análisis estructural por elementos finitos")
        canvas.restoreState()
    return cab_pie


class DocLaminax(BaseDocTemplate):
    """Documento con índice automático: cada título de sección (estilo 'h1') se
    registra como entrada del índice con su número de página."""
    def afterFlowable(self, flowable):
        if isinstance(flowable, Paragraph) and getattr(flowable.style, "name", "") == "h1":
            self.notify("TOCEntry", (0, flowable.getPlainText(), self.page))


class CanvasNumerado(canvas.Canvas):
    """Dibuja 'Página X de Y' (requiere conocer el total al final)."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._guardadas = []

    def showPage(self):
        self._guardadas.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        total = len(self._guardadas)
        for est in self._guardadas:
            self.__dict__.update(est)
            # En la PORTADA (pág. 1) no se numera: ahí el pie ya lleva la referencia/revisión.
            if self._pageNumber > 1:
                self.setFont(F_BODY, 7.5)
                self.setFillColor(GRIS)
                self.drawRightString(A4[0] - 20 * mm, 9 * mm, f"Página {self._pageNumber} de {total}")
            super().showPage()
        super().save()


# =============================================================================
# 4. CONSTRUCCIÓN DEL INFORME
# =============================================================================
def construir_pdf(pdf_path, datos):
    E = estilos()
    rep, fab, ident, pngs = datos["reporte"], datos["fabricacion"], datos["identidad"], datos["pngs"]
    res = rep.get("resultados", {})
    crit = rep.get("analisis_punto_critico", {})
    modelo = rep.get("modelo", {})
    carga = rep.get("caso_carga", {})
    solver = rep.get("solver", {})
    stats = rep.get("estadisticas_campo", {})
    equi = rep.get("verificacion_equilibrio", {})
    uniones = rep.get("auditoria_uniones", [])

    fos = res.get("factor_seguridad_minimo", 0.0)
    tw = res.get("indice_tsai_wu_maximo", 0.0)
    dmax = res.get("desplazamiento_total_max_mm", 0.0)
    rotura_N = res.get("carga_rotura_estimada_N", 0.0)
    carga_N = equi.get("carga_aplicada_N", 0.0)
    # FoS SATURADO: el campo se acota a 15; si el mínimo ES 15 el valor real es ">= 15".
    # Presentar "15.00" como exacto falsearía la precisión -> textos honestos.
    fos_sat = bool(res.get("factor_seguridad_saturado", False))
    fos_txt = "≥ 15" if fos_sat else f"{fos:.2f}"
    rotura_txt = f"> {rotura_N:.0f} N" if fos_sat else f"{rotura_N:.0f} N"
    objetivo = float(ident.get("fos_objetivo", 1.0))
    cc = crit.get("coordenadas_xyz_mm", {})
    cc_txt = f"({cc.get('X', 0)}, {cc.get('Y', 0)}, {cc.get('Z', 0)}) mm"
    # Uso de la capacidad en la zona que manda: 1/FoS. El Tsai-Wu máximo bruto no sirve para esto:
    # incluye la singularidad de los apoyos y no es proporcional a la carga.
    pct = 100.0 / max(fos, 1e-9)

    # Estado frente al CRITERIO DE ACEPTACIÓN, por fases. Que se dañe el relleno no es que la pieza
    # se rompa: lo que decide si es apta es pared y piel; el relleno puede dejarla "con reservas".
    fos_p = float(res.get("factor_seguridad_paredes_pieles", fos))
    fos_r = float(res.get("factor_seguridad_relleno", 15.0))
    fos_p_txt = "≥ 15" if fos_p >= 14.995 else f"{fos_p:.2f}"
    fos_r_txt = "≥ 15" if fos_r >= 14.995 else f"{fos_r:.2f}"
    # Un objetivo por debajo de 1 no puede declarar apta una pieza que rompe con la carga de servicio
    cumple = fos_p >= max(objetivo, 1.0)
    reservas = cumple and fos_r < max(objetivo, 1.0)
    al_limite = cumple and not reservas and fos_p <= objetivo * 1.10
    rompe = fos_p < 1.0
    h = crit.get("valores_hashin_en_este_punto", {})
    if fos_r < fos_p:
        modo = "daño en el relleno (rotura local de sus líneas)"
    elif h.get("hashin_despegue_capas", 0) > h.get("hashin_rotura_hilo", 0):
        modo = "delaminación (despegue entre capas)"
    else:
        modo = "rotura del cordón de material"
    carga_paredes_N = fos_p * carga_N
    if not cumple:
        estado, color_estado = "NO APTA", ROJO
    elif reservas:
        estado, color_estado = "APTA CON RESERVAS", AMBAR
    elif al_limite:
        estado, color_estado = "APTA (AL LÍMITE)", AMBAR
    else:
        estado, color_estado = "APTA", VERDE
    texto_relleno = (
        f"Paredes y pieles aguantan con un factor de seguridad de <b>{fos_p_txt}</b>, pero el relleno "
        f"empieza a dañarse antes (factor <b>{fos_r_txt}</b>)"
        + (": con la carga de servicio ya se rompen localmente líneas del relleno. La pieza sigue "
           "entera, pero ese daño no se recupera, así que solo es aceptable para cargas ocasionales."
           if fos_r < 1.0 else
           ", sin llegar al criterio de aceptación. El margen interno es menor que el exterior.")
    )

    def P(t, s="cuerpo"):
        return Paragraph(t, E[s])

    def H(n, t):
        # Título de sección: número en MONO ÁMBAR (estilo instrumento) + título sans + filete.
        return [Paragraph(f"<font name='{F_MONO_B}' color='#1A6E78'>{n:02d}</font>&nbsp;&nbsp;{t}", E["h1"]),
                HRFlowable(width="100%", thickness=0.8, color=AZUL,
                           spaceBefore=1, spaceAfter=8)]

    _fig = [0]

    def cap(t):
        # Leyenda de figura tipo "FIG. 01 — TÍTULO" en mono mayúscula (directriz de marca).
        _fig[0] += 1
        return Paragraph(f"FIG. {_fig[0]:02d} — {t.upper()}", E["fig"])

    flow = []

    # ---------------- PORTADA (clara, Paper) ----------------
    est_wm = ParagraphStyle('wm', fontName="PlexSans-Bd", fontSize=24, textColor=AZUL, leading=26)
    est_tag = ParagraphStyle('tag', fontName=F_MONO, fontSize=8, textColor=SLATE400, leading=12)
    est_tit_d = ParagraphStyle('td', fontName=F_TIT, fontSize=24, textColor=AZUL,
                               alignment=TA_CENTER, leading=28, spaceAfter=4)
    est_sub_d = ParagraphStyle('sd', fontName=F_BODY, fontSize=11, textColor=GRIS,
                               alignment=TA_CENTER, leading=15)
    est_nota_d = ParagraphStyle('ndk', parent=E["nota"], textColor=SLATE400)
    masthead = Table([[imagen(LOGO_COLOR, 15),
                       [Paragraph("LAMINA<font color='#EA9A33'>X</font>", est_wm),
                        Paragraph("ORTHOTROPIC FEM · FDM", est_tag)]]],
                     colWidths=[20 * mm, ANCHO_UTIL - 20 * mm])
    masthead.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                                  ("LEFTPADDING", (0, 0), (0, 0), 0),
                                  ("TOPPADDING", (0, 0), (-1, -1), 0),
                                  ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    est_eyebrow = ParagraphStyle('eye', fontName=F_MONO, fontSize=8.5, textColor=SLATE400,
                                 alignment=TA_CENTER, leading=12)
    flow += [Spacer(1, 8 * mm), masthead, Spacer(1, 3 * mm),
             Table([[""]], colWidths=[ANCHO_UTIL],
                   style=TableStyle([("LINEBELOW", (0, 0), (-1, -1), 1.0, AZUL)])),
             Spacer(1, 16 * mm),
             Paragraph("INFORME TÉCNICO · ANÁLISIS ESTRUCTURAL", est_eyebrow),
             Spacer(1, 3 * mm),
             Paragraph("INFORME DE ANÁLISIS ESTRUCTURAL", est_tit_d),
             Paragraph("Análisis por el método de los elementos finitos<br/>"
                       "Pieza fabricada por deposición de material fundido (FDM)", est_sub_d),
             Spacer(1, 6 * mm), imagen(pngs.get("portada"), ancho_mm=124), Spacer(1, 6 * mm)]

    # Tira de MÉTRICAS CLAVE en mono (homenaje al cover del kit: "instrumento de medida").
    vm_p99 = res.get("tension_von_mises_estructural_p99_MPa", 0.0)
    est_kl = ParagraphStyle('kl', fontName=F_MONO, fontSize=7, textColor=colors.HexColor("#8DA0A5"),
                            alignment=TA_CENTER, leading=10)
    est_kv = ParagraphStyle('kv', fontName=F_MONO_B, fontSize=15, textColor=INK,
                            alignment=TA_CENTER, leading=18)
    est_kv_a = ParagraphStyle('kva', parent=est_kv, textColor=AMBER)
    def _metric(lbl, val, amber=False):
        return [Paragraph(lbl, est_kl), Spacer(1, 1.5 * mm),
                Paragraph(val, est_kv_a if amber else est_kv)]
    tira = Table([[_metric("FACTOR DE SEGURIDAD", fos_txt),
                   _metric("σ VON MISES (p99)", f"{vm_p99:.2f} MPa"),
                   _metric("DESPLAZAMIENTO MÁX.", f"{dmax:.2f} mm")]],
                 colWidths=[ANCHO_UTIL / 3] * 3)
    tira.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                              ("LINEABOVE", (0, 0), (-1, 0), 0.8, LINE_300),
                              ("LINEBELOW", (0, 0), (-1, 0), 0.8, LINE_300),
                              ("LINEBEFORE", (1, 0), (2, 0), 0.5, LINE_300)]))
    flow += [tira, Spacer(1, 8 * mm)]
    estado_par = Paragraph(estado, ParagraphStyle('st', fontName=F_TIT, textColor=color_estado, fontSize=11))
    control = [[Paragraph("Proyecto", E["celb"]), Paragraph(ident["proyecto"], E["cel"]),
                Paragraph("Referencia", E["celb"]), Paragraph(ident["referencia"], E["cel"])],
               [Paragraph("Cliente", E["celb"]), Paragraph(ident["cliente"], E["cel"]),
                Paragraph("Revisión", E["celb"]), Paragraph(ident["revision"], E["cel"])],
               [Paragraph("Pieza", E["celb"]), Paragraph(datos["nombre_pieza"], E["cel"]),
                Paragraph("Fecha", E["celb"]), Paragraph(ident["fecha"], E["cel"])],
               [Paragraph("Realizado por", E["celb"]), Paragraph(ident["ingeniero"], E["cel"]),
                Paragraph("Resultado", E["celb"]), estado_par]]
    tc = Table(control, colWidths=[ANCHO_UTIL * 0.18, ANCHO_UTIL * 0.37, ANCHO_UTIL * 0.17, ANCHO_UTIL * 0.28])
    tc.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.white),
                            ("BOX", (0, 0), (-1, -1), 0.8, LINE_300),
                            ("INNERGRID", (0, 0), (-1, -1), 0.4, LINEA),
                            ("BACKGROUND", (0, 0), (0, -1), GRIS_CL),
                            ("BACKGROUND", (2, 0), (2, -1), GRIS_CL),
                            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                            ("LEFTPADDING", (0, 0), (-1, -1), 6)]))
    flow += [tc, Spacer(1, 4 * mm),
             Paragraph("Documento confidencial. Los resultados corresponden a la pieza, material y "
                       "condiciones de carga descritos en este informe.", est_nota_d), PageBreak()]

    # ---------------- ÍNDICE ----------------
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("toc0", fontName=F_BODY, fontSize=11, leading=20,
                                      leftIndent=4, firstLineIndent=-4, textColor=colors.black)]
    flow += [Paragraph("Índice", ParagraphStyle("toctit", parent=E["h1"])),
             HRFlowable(width="100%", thickness=0.8, color=AZUL, spaceBefore=1, spaceAfter=10),
             toc, PageBreak()]

    # ---------------- 1. RESUMEN EJECUTIVO ----------------
    flow += H(1, "Resumen ejecutivo")
    if not cumple:
        f1 = (f"El análisis concluye que la pieza <b>no cumple</b> el criterio de aceptación "
              f"(factor de seguridad ≥ {objetivo:g}) para la carga de servicio de {carga_N:.0f} N: "
              f"el factor de seguridad de paredes y pieles es <b>{fos_p:.2f}</b>"
              + (", e indica fallo de la pieza." if rompe else ".")
              + (f" Además, el relleno empieza a dañarse antes (factor <b>{fos_r_txt}</b>)."
                 if fos_r < fos_p else ""))
    elif reservas:
        f1 = (f"El análisis concluye que la pieza <b>cumple con reservas</b> el criterio de "
              f"aceptación (FS ≥ {objetivo:g}) para la carga de servicio de {carga_N:.0f} N. "
              + texto_relleno)
    elif al_limite:
        f1 = (f"El análisis concluye que la pieza <b>cumple, pero al límite</b>, el criterio de "
              f"aceptación (FS ≥ {objetivo:g}) para la carga de servicio de {carga_N:.0f} N: el "
              f"factor de seguridad es <b>{fos:.2f}</b>, con margen prácticamente nulo.")
    else:
        f1 = (f"El análisis concluye que la pieza <b>cumple</b> el criterio de aceptación "
              f"(FS ≥ {objetivo:g}) para la carga de servicio de {carga_N:.0f} N, con un factor de "
              f"seguridad de <b>{fos_txt}</b>.")
    flow += [P(f1),
             P(f"El desplazamiento máximo es de <b>{dmax:.2f} mm</b> y la zona más solicitada "
               f"(en {cc_txt}) trabaja al <b>{pct:.0f}%</b> de su capacidad. El primer fallo local "
               f"aparecería con <b>{rotura_txt}</b>"
               + (f", y el de paredes y pieles con {carga_paredes_N:.0f} N." if reservas else "."))]
    rec = ("No apta; requiere rediseño antes de su puesta en servicio." if not cumple else
           "Apta para cargas ocasionales; para cargas repetidas o mantenidas conviene subir el relleno."
           if reservas else
           "Apta pero sin margen; conviene reforzarla si la carga pudiera superarse." if al_limite else
           "Apta para el uso previsto.")
    flow += [P(f"<b>Recomendación:</b> {rec} (Detalle en la sección 10.)")]

    # ---------------- 2. OBJETO Y ALCANCE ----------------
    flow += H(2, "Objeto y alcance del estudio")
    flow += [P(f"El objeto del estudio es evaluar la integridad estructural de la pieza ante las "
               f"cargas de servicio indicadas, determinando deformaciones, estado tensional, "
               f"reacciones en los apoyos, factor de seguridad frente a rotura y modo de fallo más "
               f"probable. El <b>criterio de aceptación</b> establecido es un factor de seguridad "
               f"mínimo de <b>{objetivo:g}</b>. El alcance se limita al caso de carga de la sección "
               f"4; no comprende fatiga, impacto, fluencia ni efectos térmicos salvo indicación "
               f"expresa.")]

    # ---------------- 3. DESCRIPCIÓN ----------------
    flow += H(3, "Descripción de la pieza y del modelo")
    bbox = modelo.get("bbox_pieza_mm", [0, 0, 0])
    flow += [P("El modelo reproduce la pieza <b>tal como se fabrica</b>: la geometría procede de "
               "su definición CAD y la estructura interna real (paredes, relleno y orientación de "
               "los cordones) se incorpora a partir de la información de fabricación. Así, rigidez "
               "y resistencia reflejan la anisotropía real de la pieza, no la de un sólido ideal."),
             tabla_kv([("Dimensiones (X×Y×Z)", f"{bbox[0]} × {bbox[1]} × {bbox[2]} mm"),
                       ("Patrón de relleno", solver.get("patron_infill", "—")),
                       ("Material", datos["nombre_material"])], E)]

    # ---------------- 4. CASO DE CARGA ----------------
    flow += H(4, "Condiciones de contorno y caso de carga") + [
             P("Se representan las sujeciones (en azul) y las cargas aplicadas (flechas rojas).")]
    if pngs.get("setup"):
        flow += [imagen(pngs["setup"], ancho_mm=135),
                 cap("Modelo de cálculo: sujeciones y cargas."), Spacer(1, 4)]
    if carga.get("anclajes"):
        flow += [Paragraph("Sujeciones", E["h2"]),
                 tabla_datos([[a["nombre"], _loc(a), a["tipo_union"]]
                              for a in carga["anclajes"]],
                             [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.46, ANCHO_UTIL * 0.26],
                             ["Sujeción", "Localización", "Tipo de unión"], E)]
    if carga.get("fuerzas"):
        flow += [Spacer(1, 4), Paragraph("Cargas aplicadas", E["h2"]),
                 tabla_datos([[f["nombre"], _loc(f),
                               "(" + ", ".join(f"{v:.0f}" for v in f["vector_N"]) + ")",
                               f"{f['magnitud_N']:.0f}", f"{f['presion_MPa']:.2f}"]
                              for f in carga["fuerzas"]],
                             [ANCHO_UTIL * 0.18, ANCHO_UTIL * 0.40, ANCHO_UTIL * 0.18,
                              ANCHO_UTIL * 0.12, ANCHO_UTIL * 0.12],
                             ["Carga", "Localización", "Vector (N)", "Módulo (N)", "Presión (MPa)"], E)]

    # ---------------- 5. MALLA ----------------
    flow += H(5, "Malla y calidad del modelo") + [
             tabla_kv([("Tipo de elemento finito", modelo.get("tipo_elemento", "—")),
                       ("Número de elementos", f"{modelo.get('n_elementos', 0):,}".replace(",", ".")),
                       ("Tamaño medio de elemento", f"{modelo.get('tamano_elemento_mm', 0)} mm"),
                       ("Método de resolución", solver.get("metodo", "—"))], E)]
    if pngs.get("malla"):
        flow += [Spacer(1, 4), imagen(pngs["malla"], ancho_mm=130),
                 cap("Malla de elementos finitos empleada en el cálculo.")]

    # Convergencia de malla (solo si hay estudio para ESTA pieza)
    conv = datos.get("convergencia")
    if conv and conv.get("serie"):
        serie = conv["serie"]
        trabajo = serie[len(serie) // 2] if len(serie) >= 2 else serie[-1]
        err_trab = trabajo.get("error_vs_fina_pct", 0.0)
        if err_trab <= 12.0:
            txt_conv = (f"Para garantizar que el resultado no depende del tamaño de malla, el modelo "
                        f"se ha resuelto con mallas progresivamente más finas (de "
                        f"{serie[0]['n_elementos']} a {serie[-1]['n_elementos']} elementos). El "
                        f"desplazamiento global converge: la malla de trabajo queda a un "
                        f"<b>{err_trab:.1f}%</b> de una malla mucho más fina, lo que confirma que la "
                        f"solución es prácticamente independiente de la malla.")
        else:
            txt_conv = (f"El modelo se ha resuelto con mallas de {serie[0]['n_elementos']} a "
                        f"{serie[-1]['n_elementos']} elementos. <b>ATENCIÓN:</b> el desplazamiento "
                        f"todavía VARÍA de forma apreciable con la malla (la de trabajo difiere un "
                        f"<b>{err_trab:.1f}%</b> de la más fina), por lo que el resultado debe tomarse "
                        f"con cautela: conviene refinar la malla o revisar la definición de la carga "
                        f"si es muy localizada.")
        bloque = [Paragraph("Convergencia de malla", E["h2"]), P(txt_conv),
                  tabla_datos([[f"{s['n_elementos']:,}".replace(",", "."), f"{s['tamano_mm']:.2f}",
                                f"{s['desplazamiento_mm']:.3f}", f"{s.get('error_vs_fina_pct', 0):.1f} %"]
                               for s in serie],
                              [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.24, ANCHO_UTIL * 0.26, ANCHO_UTIL * 0.22],
                              ["Elementos", "Tamaño (mm)", "Despl. (mm)", "Δ vs malla fina"], E)]
        if conv.get("png"):
            bloque += [Spacer(1, 3 * mm), imagen(conv["png"], ancho_mm=150),
                       cap("Convergencia del desplazamiento con el refinado de malla.")]
        flow += [KeepTogether(bloque)]

    flow += [Spacer(1, 3), P("El detalle del método numérico y el control de calidad se recogen en "
                             "el anexo A3.", "nota")]

    # ---------------- 6. RESULTADOS ----------------
    flow += [PageBreak()] + H(6, "Resultados e interpretación")
    vm = stats.get("von_mises_MPa", {})

    flow += [KeepTogether([
        Paragraph("6.1  Desplazamientos", E["h2"]),
        P(f"La deformación máxima es de <b>{dmax:.2f} mm</b>, mostrada sobre la pieza deformada "
          "(escala exagerada) en vista isométrica y superior."),
        dos_vistas(pngs.get("desp_iso"), pngs.get("desp_top")),
        cap("Desplazamiento total (mm): vista isométrica y superior."),
        Spacer(1, 6 * mm)])]

    flow += [KeepTogether([
        Paragraph("6.2  Estado tensional (Von Mises)", E["h2"]),
        P(f"La tensión equivalente de Von Mises alcanza <b>{vm.get('max', 0)} MPa</b> "
          f"(media {vm.get('media', 0)} MPa). El histograma muestra qué fracción del volumen "
          f"trabaja a cada nivel de tensión. Es la tensión en el material a la deformación de cada "
          f"elemento. El Factor de Seguridad no se toma del pico de un elemento: se promedia en "
          f"{res.get('radio_critico_mm', 1.0):.1f} mm, fuera de la zona de "
          f"{res.get('radio_apoyo_mm', 3.0):.1f} mm junto a los apoyos ideales."),
        dos_vistas(pngs.get("vm_iso"), pngs.get("vm_top")),
        cap("Tensión de Von Mises (MPa): vista isométrica y superior.")])]
    if pngs.get("hist"):
        flow += [KeepTogether([Spacer(1, 3 * mm), imagen(pngs["hist"], ancho_mm=150),
                               cap("Distribución del volumen por nivel de tensión."), Spacer(1, 6 * mm)])]

    txt_tw = ((f"El factor de seguridad de la zona crítica, en {cc_txt}, es <b>{fos_txt}</b>: por encima "
               f"de 1, por lo que <b>no se prevé fallo</b>. De superarse la carga, el fallo se iniciaría "
               f"por <b>{modo}</b>.") if fos >= 1.0 else
              (f"El factor de seguridad de la zona crítica, en {cc_txt}, es <b>{fos_txt}</b> (por debajo "
               f"de 1): se prevé <b>{modo}</b> en esa zona.")) + (" " + texto_relleno if reservas else "")
    flow += [KeepTogether([Paragraph("6.3  Índice de fallo y zona crítica", E["h2"]), P(txt_tw),
                           dos_vistas(pngs.get("tw_iso"), pngs.get("tw_top")),
                           cap("Índice de Tsai-Wu (escala recortada al p99; rojo = zona "
                               "más solicitada). El margen real lo da el factor de seguridad.")])]
    if pngs.get("tw_det"):
        flow += [KeepTogether([Spacer(1, 4 * mm), imagen(pngs["tw_det"], ancho_mm=120),
                               cap("Detalle de la zona crítica (punto marcado en rojo)."),
                               Spacer(1, 6 * mm)])]

    bloque_reac = [Paragraph("6.4  Reacciones en los apoyos", E["h2"]),
                   P("Fuerzas de reacción que la pieza transmite a sus sujeciones bajo la carga "
                     "aplicada. Son el dato de partida para dimensionar tornillos, adhesivos o "
                     "soportes.")]
    if uniones:
        filas = [[u.get("anclaje", "—"),
                  f"{u.get('reaccion_N', {}).get('Fx', 0):.1f}",
                  f"{u.get('reaccion_N', {}).get('Fy', 0):.1f}",
                  f"{u.get('reaccion_N', {}).get('Fz', 0):.1f}",
                  f"{u.get('reaccion_N', {}).get('Total', 0):.1f}",
                  f"{u.get('area_mm2', 0):.1f}"] for u in uniones]
        bloque_reac.append(tabla_datos(filas,
                           [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.14, ANCHO_UTIL * 0.14,
                            ANCHO_UTIL * 0.14, ANCHO_UTIL * 0.16, ANCHO_UTIL * 0.14],
                           ["Apoyo", "Fx (N)", "Fy (N)", "Fz (N)", "|F| (N)", "Área (mm²)"], E))
    else:
        bloque_reac.append(P("No se han definido apoyos con reacción reportable."))
    flow += [KeepTogether(bloque_reac)]

    # ---------------- 7. EVALUACIÓN DE SEGURIDAD ----------------
    flow += H(7, "Evaluación de seguridad")
    flow += [tabla_kv([("Criterio de aceptación", f"Factor de seguridad ≥ {objetivo:g}"),
                       ("Factor de seguridad (mínimo)", fos_txt),
                       ("  en paredes y pieles", fos_p_txt),
                       ("  en el relleno", fos_r_txt),
                       ("Carga de servicio aplicada", f"{carga_N:.0f} N"),
                       ("Carga del primer fallo local", rotura_txt),
                       ("Modo de fallo " + ("(potencial)" if not rompe else ""), modo)],
                      E, resaltar=1)]
    flow += [KeepTogether([
        Spacer(1, 3),
        P("La curva carga–desplazamiento resume el margen disponible: la respuesta es lineal hasta "
          "el inicio del fallo, marcado en rojo."),
        imagen(pngs.get("carga_despl"), ancho_mm=150),
        cap("Carga frente a desplazamiento, con el punto de servicio y la rotura estimada.")])] \
        if pngs.get("carga_despl") else []

    # ---------------- 8. FABRICACIÓN ----------------
    c = fab["coste"]
    flow += H(8, "Fabricación (peso, coste y tiempo)") + [
             tabla_kv([("Peso de la pieza", f"{fab['masa_g']} g  ({fab['volumen_cm3']} cm³)"),
                       ("Tiempo de impresión", fab["tiempo_legible"]),
                       ("Coste de material", f"{c['material_eur']:.2f} €"),
                       ("Coste de máquina", f"{c['maquina_eur']:.2f} €"),
                       ("Coste fijo / margen", f"{c['fijo_eur']:.2f} €  /  {c['margen_pct']:.0f} %"),
                       ("COSTE TOTAL ESTIMADO", f"{c['total_eur']:.2f} €")], E, resaltar=5)]

    # ---------------- 9. LIMITACIONES ----------------
    flow += H(9, "Limitaciones y validez") + [
             P("Los resultados son válidos dentro de las hipótesis del análisis: "
               "(i) comportamiento elástico-lineal (no se modela plastificación ni el "
               "comportamiento posterior al inicio del fallo); (ii) pequeñas deformaciones; "
               "(iii) cargas estáticas, sin fatiga ni impacto; (iv) sujeciones idealizadas como "
               "rígidas en las superficies indicadas; y (v) validez para la pieza fabricada con "
               "los parámetros de fabricación considerados.")]
    if not modelo.get("material_calibrado", False):
        flow += [P("<b>Material sin calibrar.</b> Las resistencias son de literatura, no del filamento y "
                   "la impresora con que se fabrica. Frente a ensayos publicados de dos laboratorios, la "
                   "rigidez se predice con un ±8 %, pero la carga de rotura salió entre el 48 % y el 120 % "
                   "de la medida, según el filamento y la impresora. El factor de seguridad de este "
                   "informe es orientativo y puede ser optimista hasta un 20 %. Para usarlo como dato de "
                   "diseño, el material debe calibrarse con 3-5 probetas de tracción del mismo filamento "
                   "y la misma impresora.")]
    est_legal = ParagraphStyle('legal', parent=E["cuerpo"], fontSize=8, leading=11, textColor=GRIS,
                               spaceAfter=0)
    aviso = Table([[Paragraph(
        AVISO_LEGAL, est_legal)]], colWidths=[ANCHO_UTIL])
    aviso.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE_300),
                               ("BACKGROUND", (0, 0), (-1, -1), GRIS_CL),
                               ("LEFTPADDING", (0, 0), (-1, -1), 7), ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                               ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))
    flow += [Spacer(1, 3 * mm), KeepTogether(aviso)]

    # ---------------- 10. CONCLUSIONES ----------------
    flow += H(10, "Conclusiones y recomendaciones")
    if not cumple:
        flow += [P(f"Tras el análisis por elementos finitos de la pieza <b>{datos['nombre_pieza']}</b> "
                   f"bajo una carga de servicio de {carga_N:.0f} N, se concluye que <b>no satisface</b> "
                   f"el criterio de aceptación (factor de seguridad ≥ {objetivo:g}): el factor mínimo "
                   f"de paredes y pieles es {fos_p:.2f}" + (", e indica fallo de la pieza." if rompe else ".") +
                   f" El desplazamiento máximo es de {dmax:.2f} mm."),
                 P(f"La zona crítica se sitúa en {cc_txt}, con modo de fallo por <b>{modo}</b>. El primer "
                   f"fallo local aparecería con {rotura_N:.0f} N, frente a los {carga_N:.0f} N de servicio."),
                 P("<b>Recomendaciones:</b> reforzar la zona crítica (mayor densidad de relleno o "
                   "número de perímetros, o reorientar la impresión para alinear los cordones con la "
                   "carga), suavizar la geometría para reducir la concentración de tensiones, o "
                   "limitar la carga de uso por debajo de la admisible. Se aconseja repetir el "
                   "análisis tras el rediseño.")]
    else:
        cierre = ("apta con reservas" if reservas else
                  "apta, si bien trabaja muy cerca de su límite" if al_limite else "apta para el uso previsto")
        flow += [P(f"Tras el análisis por elementos finitos de la pieza <b>{datos['nombre_pieza']}</b> "
                   f"bajo una carga de servicio de {carga_N:.0f} N, se concluye que es <b>{cierre}</b>: "
                   f"cumple el criterio de aceptación (factor de seguridad ≥ {objetivo:g}) en paredes y "
                   f"pieles con un valor de {fos_p_txt}, y presenta un desplazamiento máximo de {dmax:.2f} mm, compatible con "
                   f"un funcionamiento estructural correcto."),
                 P(f"La zona más solicitada se sitúa en {cc_txt}, trabajando al {pct:.0f}% de su "
                   f"capacidad; de superarse la carga, el fallo se iniciaría por "
                   f"<b>{modo}</b>. El primer fallo local aparecería con {rotura_txt}.")]
        if reservas:
            flow += [P(texto_relleno),
                     P("<b>Recomendaciones:</b> para cargas repetidas o mantenidas, subir la densidad de "
                       "relleno o cambiar a un patrón más resistente y repetir el análisis. Para cargas "
                       "ocasionales, la pieza puede ponerse en servicio.")]
        elif al_limite:
            flow += [P("<b>Recomendaciones:</b> al ser el margen reducido, se aconseja reforzar la "
                       "zona crítica (más relleno o perímetros) o confirmar que la carga real no "
                       "superará la de servicio.")]
        else:
            flow += [P("<b>Recomendaciones:</b> la pieza puede ponerse en servicio para el caso "
                       "analizado. Si se buscara optimizar peso o coste, existe margen para reducir "
                       "material en las zonas menos solicitadas, verificándolo con un nuevo análisis.")]

    # ---------------- 11. ANEXOS ----------------
    flow += [PageBreak()] + H(11, "Anexos") + [
             Paragraph("A1. Resultados numéricos", E["h2"]),
             tabla_datos([
                 ["Desplazamiento máximo", f"{dmax:.4f} mm"],
                 ["Tsai-Wu máximo / p99 estructural",
                  f"{tw:.3f} / {res.get('indice_tsai_wu_estructural_p99', 0):.3f}"],
                 ["Von Mises máx / medio / mín",
                  f"{vm.get('max', 0)} / {vm.get('media', 0)} / {vm.get('min', 0)} MPa"],
                 ["Von Mises p99 estructural", f"{res.get('tension_von_mises_estructural_p99_MPa', 0)} MPa"],
                 ["Factor de seguridad mínimo", fos_txt],
                 ["  en paredes y pieles", f"{res.get('factor_seguridad_paredes_pieles', '—')}"],
                 ["  en el relleno (primer daño interno)", f"{res.get('factor_seguridad_relleno', '—')}"],
                 ["Hashin rotura de cordón (crítico)", f"{h.get('hashin_rotura_hilo', 0)}"],
                 ["Hashin delaminación (crítico)", f"{h.get('hashin_despegue_capas', 0)}"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Magnitud", "Valor"], E),
             Spacer(1, 6), Paragraph("A2. Datos del modelo numérico", E["h2"]),
             tabla_datos([
                 ["Elementos", f"{modelo.get('n_elementos', 0)}"],
                 ["Tipo de elemento", modelo.get("tipo_elemento", "—")],
                 ["Tamaño de elemento", f"{modelo.get('tamano_elemento_mm', 0)} mm"],
                 ["Registro estructura interna (desviación)",
                  f"{modelo.get('alineacion_stl_gcode', {}).get('error_medio_mm', 0)} mm"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Parámetro", "Valor"], E)]

    # A3 — Método numérico y control de calidad (enriquecido)
    tol = solver.get("tolerancia_rtol")
    tol_txt = f"{tol:.0e}".replace("e-0", "e-") if tol else "—"
    iters = solver.get("iteraciones_cg")
    flow += [Spacer(1, 6), Paragraph("A3. Método numérico y control de calidad", E["h2"]),
             tabla_datos([
                 ["Formulación", solver.get("formulacion", "Elementos finitos (Galerkin)")],
                 ["Elemento", modelo.get("tipo_elemento", "—")],
                 ["Esquema de resolución", solver.get("metodo", "—")
                  + (f" — {iters} iteraciones" if iters else "")],
                 ["Precondicionador", solver.get("precondicionador", "—")],
                 ["Tolerancia de convergencia (relativa)", tol_txt],
                 ["Verificación del motor",
                  "Contrastado con soluciones analíticas (tracción, flexión, rotación, térmico)"],
                 ["Versión del motor", f"LAMINAX {rep.get('motor', {}).get('version', '—')}"],
                 ["Huella de entradas (SHA1)",
                  " · ".join(f"{k}: {v}" for k, v in
                             rep.get('motor', {}).get('huella_entradas', {}).items()) or "—"],
             ], [ANCHO_UTIL * 0.42, ANCHO_UTIL * 0.58], ["Aspecto", "Detalle"], E)]
    flow += [Spacer(1, 4), P("Comprobación de equilibrio global (la resultante de reacciones debe "
                             "igualar la carga aplicada, 3ª ley de Newton):", "nota"),
             tabla_datos([
                 ["Carga aplicada", f"{equi.get('carga_aplicada_N', 0):.2f} N"],
                 ["Reacción total", f"{equi.get('reaccion_total_N', 0):.2f} N"],
                 ["Error relativo de equilibrio", f"{equi.get('error_relativo_pct', 0):.3f} %"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Comprobación", "Valor"], E)]
    flow += [Spacer(1, 6), P("Fuente de peso y tiempo: " + fab["fuente_datos"] +
                             ". Cálculo realizado con LAMINAX (motor FEM ortótropo, dolfinx 0.10).",
                             "nota")]

    doc = DocLaminax(pdf_path, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                     topMargin=20 * mm, bottomMargin=18 * mm,
                     title=f"{ident['proyecto']} — {ident['referencia']}",
                     author=ident["empresa"])
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="main")
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=_hazte_cab_pie(ident))])
    # multiBuild: dos pasadas para que el índice conozca los números de página.
    doc.multiBuild(flow, canvasmaker=CanvasNumerado)
    return pdf_path


# =============================================================================
# 5. ORQUESTACIÓN
# =============================================================================
def main():
    ap = argparse.ArgumentParser(description="LAMINAX - Informe profesional (PASO 3)")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="MATERIALES/pla.json")
    args = ap.parse_args()

    with open(args.config) as f:
        config = json.load(f)
    with open(args.mat) as f:
        material = json.load(f)

    arch = config["archivos"]
    out_dir = os.path.dirname(arch.get("output_report", "RESULTADOS/x")) or "RESULTADOS"
    render_dir = os.path.join(out_dir, "render")   # imágenes intermedias en su subcarpeta (orden)
    os.makedirs(render_dir, exist_ok=True)
    print("📄 LAMINAX — PASO 3: informe profesional")

    with open(arch["output_report"]) as f:
        reporte = json.load(f)
    vtu = os.path.join(out_dir, "resultados.vtu")
    if not os.path.exists(vtu):
        raise SystemExit(f"❌ No existe {vtu}. Ejecuta antes resuelve.py.")
    grid = pv.read(vtu)
    if isinstance(grid, pv.MultiBlock):
        grid = grid.combine()

    cc = reporte.get("analisis_punto_critico", {}).get("coordenadas_xyz_mm")
    crit = [cc.get("X", 0), cc.get("Y", 0), cc.get("Z", 0)] if cc else None
    cargas = reporte.get("caso_carga", {})

    print("   🖼️  Renderizando vistas 3D...")
    pngs = renderizar(grid, render_dir, crit=crit,
                      anclajes=cargas.get("anclajes", []), fuerzas=cargas.get("fuerzas", []))

    print("   📈 Generando gráficas...")
    res = reporte.get("resultados", {})
    vmst = reporte.get("estadisticas_campo", {}).get("von_mises_MPa", {})
    try:
        pngs["hist"] = grafica_histograma(grid, os.path.join(render_dir, "graf_hist.png"),
                                          res.get("tension_von_mises_estructural_p99_MPa", 0),
                                          vmst.get("max", 0))
    except Exception as e:
        print(f"      (aviso: histograma no generado: {e})")
    try:
        pngs["carga_despl"] = grafica_carga_despl(
            os.path.join(render_dir, "graf_carga_despl.png"),
            res.get("desplazamiento_total_max_mm", 0),
            reporte.get("verificacion_equilibrio", {}).get("carga_aplicada_N", 0),
            res.get("factor_seguridad_minimo", 1.0))
    except Exception as e:
        print(f"      (aviso: curva carga-desplazamiento no generada: {e})")

    # Estudio de convergencia (solo si existe y corresponde a esta misma pieza)
    conv = None
    conv_path = os.path.join(out_dir, "convergencia.json")
    pieza_stl = os.path.basename(arch.get("input_stl", ""))
    if os.path.exists(conv_path):
        with open(conv_path) as f:
            cj = json.load(f)
        # Consistencia: la convergencia debe corresponder a ESTA pieza Y a este caso (su
        # desplazamiento de referencia debe parecerse al del reporte). Si no, está rancia
        # (de otro config/estado) y se omite para no mostrar datos contradictorios.
        d_rep = reporte.get("resultados", {}).get("desplazamiento_total_max_mm", 0.0)
        d_ref = cj.get("referencia_desplazamiento_mm", 0.0)
        consistente = d_rep > 0 and d_ref > 0 and abs(d_ref - d_rep) <= 0.5 * d_rep
        if cj.get("pieza") == pieza_stl and cj.get("serie") and consistente:
            print("   📐 Incorporando estudio de convergencia de malla...")
            cj["png"] = grafica_convergencia(cj["serie"], os.path.join(render_dir, "graf_convergencia.png"))
            conv = cj
        elif cj.get("pieza") == pieza_stl and not consistente:
            print(f"   (convergencia.json desfasado del caso actual: ref {d_ref} vs reporte "
                  f"{d_rep} mm; se omite. Re-ejecuta convergencia.py para este config.)")
        else:
            print("   (hay convergencia.json pero es de otra pieza; se omite)")

    print("   ⚖️  Peso, coste y tiempo...")
    fab = peso_coste_tiempo(arch["input_gcode"], material, config)

    inf = config.get("informe", {})
    identidad = {
        "empresa": inf.get("empresa") or "LAMINAX",
        "cliente": inf.get("cliente") or "—",
        "proyecto": inf.get("proyecto") or "Estudio estructural de pieza FDM",
        "referencia": inf.get("referencia") or "—",
        "revision": inf.get("revision") or "—",
        "ingeniero": inf.get("ingeniero") or "—",
        "fos_objetivo": inf.get("fos_objetivo", 1.0),
        "fecha": datetime.date.today().isoformat(),
    }
    pdf_path = arch.get("output_pdf", os.path.join(out_dir, "informe.pdf"))
    print("   📝 Componiendo el documento...")
    construir_pdf(pdf_path, {
        "reporte": reporte, "fabricacion": fab, "pngs": pngs, "identidad": identidad,
        "convergencia": conv,
        "nombre_pieza": os.path.basename(arch.get("input_stl", "—")),
        "nombre_material": material.get("nombre", os.path.basename(args.mat)),
    })
    print(f"✅ Informe generado: {pdf_path}")


if __name__ == "__main__":
    main()
