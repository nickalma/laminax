"""
report.py  —  PASO 3 del pipeline LAMINAX
==========================================
Informe de ingeniería en PDF: portada con control documental, resumen ejecutivo,
alcance, descripción, caso de carga (figura), malla (con imagen), resultados con
varias vistas y GRÁFICAS (distribución de tensión, curva carga–desplazamiento),
reacciones, evaluación de seguridad frente a un criterio de aceptación, fabricación,
limitaciones, conclusiones y anexos (incl. método numérico y control de calidad).

Tipografía: Georgia (cuerpo) + Trebuchet MS (títulos). Paginación "X de Y".

Uso:  python report.py --config config.json --mat materials/pla.json
"""
import os
import subprocess
import sys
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

from manufacturing import peso_coste_tiempo

pv.OFF_SCREEN = True

AQUI = os.path.dirname(os.path.abspath(__file__))
FUENTES = os.path.join(AQUI, "assets", "fonts")
LOGO_COLOR = os.path.join(AQUI, "assets", "logo_color.png")
LOGO_WHITE = os.path.join(AQUI, "assets", "logo_white.png")
LOGO_DARK = os.path.join(AQUI, "assets", "logo_dark.png")   # láminas blancas + acento ámbar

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
AVISO_LEGAL = ("<b>Legal notice.</b> Report generated automatically with LAMINAX, free software (MIT "
               "licence) provided \"as is\", without warranty of any kind. The results are estimates from a "
               "numerical model built from the geometry, G-code and material given by whoever ran the "
               "analysis; they are not a certification and do not replace testing. Before the part is used "
               "where its failure could harm people or property, a competent engineer must review the "
               "analysis and validate it with tests. The LAMINAX authors are not liable for any damage "
               "arising from its use.")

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
    u = grid.point_data.get("Displacement_mm")
    dmax = float(np.linalg.norm(u, axis=1).max()) if u is not None else 0.0
    return 0.0 if dmax < 1e-12 else 0.08 * diag / dmax


def _vista(pl, vista):
    {"iso": pl.view_isometric, "top": pl.view_xy,
     "front": pl.view_xz, "side": pl.view_yz}.get(vista, pl.view_isometric)()


def _plot(grid, escalares, titulo, png, cmap, deformar=False, clim=None,
          vista="iso", foco=None, zoom=1.0, marcador=None):
    g = grid.warp_by_vector("Displacement_mm", factor=_factor_warp(grid)) \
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
    if cond.get("type") == "region":
        from regions import MarcoSTL, en_region
        return en_region(cond["triangles"], cond["stl"], MarcoSTL.desde_dict(cond["stl_frame"]), centers, normales)
    if cond.get("type") == "box" and cond.get("coords"):
        c = cond["coords"]
        xlo, xhi = sorted(c[0:2]); ylo, yhi = sorted(c[2:4]); zlo, zhi = sorted(c[4:6])
        m = ((centers[:, 0] >= xlo) & (centers[:, 0] <= xhi) &
             (centers[:, 1] >= ylo) & (centers[:, 1] <= yhi) &
             (centers[:, 2] >= zlo) & (centers[:, 2] <= zhi))
    else:
        info = _plano_cara(cond.get("face"), b)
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
    if cond.get("face"):
        return cond["face"]
    if cond.get("type") == "region":
        return "picked faces"
    if cond.get("type") == "box" and cond.get("coords"):
        c = cond["coords"]
        cara_n = f", facing {cond['normal']}" if cond.get("normal") else ""
        return (f"box X[{min(c[0],c[1]):.0f},{max(c[0],c[1]):.0f}] "
                f"Y[{min(c[2],c[3]):.0f},{max(c[2],c[3]):.0f}] "
                f"Z[{min(c[4],c[5]):.0f},{max(c[4],c[5]):.0f}]{cara_n}")
    if cond.get("type") == "cylinder":
        return "cylinder (e.g. bolt hole)"
    return cond.get("type") or "—"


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
    p["portada"] = os.path.join(od, "render_cover.png")
    pl.screenshot(p["portada"], transparent_background=True); pl.close(); _recortar(p["portada"])
    # Malla
    try:
        p["mesh"] = _render_malla(grid, os.path.join(od, "render_mesh.png"))
    except Exception as e:
        print(f"      (warning: mesh not rendered: {e})")
    # Setup
    try:
        p["setup"] = _render_setup(grid, anclajes or [], fuerzas or [],
                                   os.path.join(od, "render_setup.png"))
    except Exception as e:
        print(f"      (warning: load case not rendered: {e})")
    if "Displacement_mm" in grid.point_data:
        grid.point_data["|Displacement| (mm)"] = np.linalg.norm(
            grid.point_data["Displacement_mm"], axis=1)
        p["desp_iso"] = _plot(grid, "|Displacement| (mm)", "Displ. (mm)",
                              os.path.join(od, "render_displacement_iso.png"), "viridis", True, vista="iso", zoom=1.15)
        p["desp_top"] = _plot(grid, "|Displacement| (mm)", "Displ. (mm)",
                              os.path.join(od, "render_displacement_top.png"), "viridis", True, vista="top", zoom=1.05)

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
            p["tw_det"] = _plot(grid_pt, "Tsai_Wu", "Tsai-Wu (detail)",
                                os.path.join(od, "render_tw_detail.png"), "RdYlGn_r", True,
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
    ax.axvline(vm_max, color=H_ROJO, ls="--", lw=1.6, label=f"max = {vm_max:.1f} MPa")
    ax.set_xlabel("Von Mises stress (MPa)")
    ax.set_ylabel("% of the volume")
    ax.set_title("Part volume by stress level")
    ax.legend(frameon=False, fontsize=9)
    ax.grid(alpha=0.25)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(png); plt.close(fig)
    return png


def grafica_convergencia(serie, png):
    n = [s["n_elements"] for s in serie]
    d = [s["displacement_mm"] for s in serie]
    fig, ax = plt.subplots(figsize=(7.2, 3.0), dpi=150)
    ax.plot(n, d, "o-", color=H_AZUL, lw=2, ms=8)
    ax.set_xscale("log")
    ax.set_xlabel("Number of elements (log scale)")
    ax.set_ylabel("Max displacement (mm)")
    ax.set_title("Mesh convergence (global response)")
    ax.grid(alpha=0.25, which="both")
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    fig.tight_layout(); fig.savefig(png); plt.close(fig)
    return png


def grafica_carga_despl(png, d_max, F_app, fos):
    d_rot, F_rot = d_max * fos, F_app * fos
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=150)
    xmax = max(d_rot, d_max) * 1.15
    ax.plot([0, d_rot], [0, F_rot], color=H_AZUL, lw=2, label="Elastic response")
    ax.scatter([d_max], [F_app], color=H_VERDE, zorder=5, s=45)
    ax.annotate(f"Service\n{F_app:.0f} N", (d_max, F_app), textcoords="offset points",
                xytext=(8, -18), fontsize=9, color=H_VERDE)
    ax.scatter([d_rot], [F_rot], color=H_ROJO, zorder=5, s=45)
    ax.annotate(f"Estimated failure\n{F_rot:.0f} N", (d_rot, F_rot), textcoords="offset points",
                xytext=(-20, 8), fontsize=9, color=H_ROJO)
    ax.set_xlim(0, xmax); ax.set_ylim(0, F_rot * 1.15)
    ax.set_xlabel("Displacement at the load (mm)")
    ax.set_ylabel("Applied load (N)")
    ax.set_title("Load–displacement curve (linear elastic model)")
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


def puede_dibujar():
    """¿Funciona aquí el dibujo 3D sin pantalla? En un Linux sin escritorio ni OSMesa, VTK no lanza un
    error: mata el proceso, con el cálculo ya hecho. Por eso se prueba en un proceso aparte.
    LAMINAX_RENDER=0 lo apaga a mano."""
    if os.environ.get("LAMINAX_RENDER") == "0":
        return False
    if not sys.platform.startswith("linux"):
        return True
    prueba = ("import pyvista as pv; p = pv.Plotter(off_screen=True, window_size=[64, 64]); "
              "p.add_mesh(pv.Sphere()); assert p.screenshot(return_img=True).std() > 0")
    try:
        return subprocess.run([sys.executable, "-c", prueba], capture_output=True, timeout=120).returncode == 0
    except subprocess.TimeoutExpired:
        return False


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
            canvas.drawString(20 * mm, 9 * mm, "LAMINAX  ·  ORTHOTROPIC FEA FOR FDM PARTS")
            canvas.drawRightString(w - 20 * mm, 9 * mm, meta["fecha"])
            canvas.restoreState()
            return
        if doc.page > 1:
            try:
                canvas.drawImage(LOGO_COLOR, 20 * mm, h - 16 * mm, width=6 * mm, height=6 * mm,
                                 mask="auto", preserveAspectRatio=True)
            except Exception:
                pass
            canvas.setFont(F_TIT, 9); canvas.setFillColor(PETROL700)
            canvas.drawString(28 * mm, h - 14 * mm, "LAMINAX")
            canvas.setFont(F_MONO, 7.5); canvas.setFillColor(SLATE400)
            canvas.drawRightString(w - 20 * mm, h - 14 * mm, meta["project"][:80])
            canvas.setStrokeColor(LINE_300); canvas.setLineWidth(0.6)
            canvas.line(20 * mm, h - 17.5 * mm, w - 20 * mm, h - 17.5 * mm)
        canvas.setStrokeColor(LINE_300); canvas.setLineWidth(0.6)
        canvas.line(20 * mm, 14 * mm, w - 20 * mm, 14 * mm)
        canvas.setFont(F_BODY, 7.5); canvas.setFillColor(SLATE400)
        canvas.drawString(20 * mm, 9 * mm,
                          "LAMINAX · finite element analysis · free software, no warranty, not a certification")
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
            # En la PORTADA (pág. 1) no se numera.
            if self._pageNumber > 1:
                self.setFont(F_BODY, 7.5)
                self.setFillColor(GRIS)
                self.drawRightString(A4[0] - 20 * mm, 9 * mm, f"Page {self._pageNumber} of {total}")
            super().showPage()
        super().save()


# =============================================================================
# 4. CONSTRUCCIÓN DEL INFORME
# =============================================================================
def construir_pdf(pdf_path, datos):
    E = estilos()
    rep, fab, ident, pngs = datos["reporte"], datos["manufacturing"], datos["identidad"], datos["pngs"]
    res = rep.get("results", {})
    crit = rep.get("critical_point_analysis", {})
    modelo = rep.get("model", {})
    carga = rep.get("load_case", {})
    solver = rep.get("solver", {})
    stats = rep.get("field_statistics", {})
    equi = rep.get("equilibrium_check", {})
    uniones = rep.get("joint_check", [])

    fos = res.get("safety_factor_min", 0.0)
    tw = res.get("tsai_wu_index_max", 0.0)
    dmax = res.get("max_displacement_mm", 0.0)
    rotura_N = res.get("estimated_failure_load_N", 0.0)
    carga_N = equi.get("applied_load_N", 0.0)
    # FoS SATURADO: el campo se acota a 15; si el mínimo ES 15 el valor real es ">= 15".
    # Presentar "15.00" como exacto falsearía la precisión -> textos honestos.
    fos_sat = bool(res.get("safety_factor_saturated", False))
    fos_txt = "≥ 15" if fos_sat else f"{fos:.2f}"
    rotura_txt = f"> {rotura_N:.0f} N" if fos_sat else f"{rotura_N:.0f} N"
    objetivo = float(ident.get("target_fos", 1.0))
    cc = crit.get("coordinates_xyz_mm", {})
    cc_txt = f"({cc.get('X', 0)}, {cc.get('Y', 0)}, {cc.get('Z', 0)}) mm"
    # Uso de la capacidad en la zona que manda: 1/FoS. El Tsai-Wu máximo bruto no sirve para esto:
    # incluye la singularidad de los apoyos y no es proporcional a la carga.
    pct = 100.0 / max(fos, 1e-9)

    # Estado frente al CRITERIO DE ACEPTACIÓN, por fases. Que se dañe el relleno no es que la pieza
    # se rompa: lo que decide si es apta es pared y piel; el relleno puede dejarla "con reservas".
    fos_p = float(res.get("safety_factor_walls_skins", fos))
    fos_r = float(res.get("safety_factor_infill", 15.0))
    fos_p_txt = "≥ 15" if fos_p >= 14.995 else f"{fos_p:.2f}"
    fos_r_txt = "≥ 15" if fos_r >= 14.995 else f"{fos_r:.2f}"
    # Un objetivo por debajo de 1 no puede declarar apta una pieza que rompe con la carga de servicio
    cumple = fos_p >= max(objetivo, 1.0)
    reservas = cumple and fos_r < max(objetivo, 1.0)
    al_limite = cumple and not reservas and fos_p <= objetivo * 1.10
    rompe = fos_p < 1.0
    h = crit.get("hashin_values_at_this_point", {})
    if fos_r < fos_p:
        modo = "infill damage (local breakage of its lines)"
    elif h.get("hashin_layer_separation", 0) > h.get("hashin_bead_fracture", 0):
        modo = "delamination (layers separating)"
    else:
        modo = "bead rupture (the deposited material breaks)"
    carga_paredes_N = fos_p * carga_N
    if not cumple and fos_p < 1.0:
        estado, color_estado = "FAILS", ROJO
    elif not cumple:      # aguanta la carga, pero sin el margen pedido
        estado, color_estado = "BELOW TARGET", AMBAR
    elif reservas:
        estado, color_estado = "PASSES WITH RESERVATIONS", AMBAR
    elif al_limite:
        estado, color_estado = "PASSES (MARGINAL)", AMBAR
    else:
        estado, color_estado = "PASSES", VERDE
    texto_relleno = (
        f"Walls and skins hold with a safety factor of <b>{fos_p_txt}</b>, but the infill starts to "
        f"be damaged earlier (factor <b>{fos_r_txt}</b>)"
        + (": at the service load some infill lines already break locally. The part stays whole, "
           "but that damage does not recover, so it is acceptable only for occasional loads."
           if fos_r < 1.0 else
           ", below the acceptance criterion. The internal margin is smaller than the external one.")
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

    def vistas(p1, p2, pie):
        """Dos vistas con su pie, o nada si no se pudieron dibujar."""
        return [dos_vistas(p1, p2), cap(pie)] if (p1 or p2) else []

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
             Paragraph("TECHNICAL REPORT · STRUCTURAL ANALYSIS", est_eyebrow),
             Spacer(1, 3 * mm),
             Paragraph(ident["project"], est_tit_d),
             Paragraph("Finite element analysis<br/>"
                       "Part made by fused deposition modelling (FDM)", est_sub_d),
             Spacer(1, 6 * mm), imagen(pngs.get("portada"), ancho_mm=124), Spacer(1, 6 * mm)]

    # Tira de MÉTRICAS CLAVE en mono (homenaje al cover del kit: "instrumento de medida").
    vm_p99 = res.get("von_mises_p99_MPa", 0.0)
    est_kl = ParagraphStyle('kl', fontName=F_MONO, fontSize=7, textColor=colors.HexColor("#8DA0A5"),
                            alignment=TA_CENTER, leading=10)
    est_kv = ParagraphStyle('kv', fontName=F_MONO_B, fontSize=15, textColor=INK,
                            alignment=TA_CENTER, leading=18)
    est_kv_a = ParagraphStyle('kva', parent=est_kv, textColor=AMBER)
    def _metric(lbl, val, amber=False):
        return [Paragraph(lbl, est_kl), Spacer(1, 1.5 * mm),
                Paragraph(val, est_kv_a if amber else est_kv)]
    tira = Table([[_metric("SAFETY FACTOR", fos_txt),
                   _metric("σ VON MISES (p99)", f"{vm_p99:.2f} MPa"),
                   _metric("MAX DISPLACEMENT", f"{dmax:.2f} mm")]],
                 colWidths=[ANCHO_UTIL / 3] * 3)
    tira.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                              ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                              ("LINEABOVE", (0, 0), (-1, 0), 0.8, LINE_300),
                              ("LINEBELOW", (0, 0), (-1, 0), 0.8, LINE_300),
                              ("LINEBEFORE", (1, 0), (2, 0), 0.5, LINE_300)]))
    flow += [tira, Spacer(1, 8 * mm)]
    estado_par = Paragraph(estado, ParagraphStyle('st', fontName=F_TIT, textColor=color_estado, fontSize=11))
    control = [[Paragraph("Project", E["celb"]), Paragraph(ident["project"], E["cel"]),
                Paragraph("Date", E["celb"]), Paragraph(ident["fecha"], E["cel"])],
               [Paragraph("Part", E["celb"]), Paragraph(datos["nombre_pieza"], E["cel"]),
                Paragraph("Material", E["celb"]), Paragraph(datos["nombre_material"], E["cel"])],
               [Paragraph("Prepared by", E["celb"]), Paragraph(ident["engineer"], E["cel"]),
                Paragraph("Result", E["celb"]), estado_par]]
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
             Paragraph("The results apply only to the part, material and load case described in this "
                       "report. Not a certification: see the legal notice in section 9.", est_nota_d), PageBreak()]

    # ---------------- ÍNDICE ----------------
    toc = TableOfContents()
    toc.levelStyles = [ParagraphStyle("toc0", fontName=F_BODY, fontSize=11, leading=20,
                                      leftIndent=4, firstLineIndent=-4, textColor=colors.black)]
    flow += [Paragraph("Contents", ParagraphStyle("toctit", parent=E["h1"])),
             HRFlowable(width="100%", thickness=0.8, color=AZUL, spaceBefore=1, spaceAfter=10),
             toc, PageBreak()]

    # ---------------- 1. RESUMEN EJECUTIVO ----------------
    flow += H(1, "Executive summary")
    if not cumple:
        f1 = (f"The analysis concludes that the part <b>does not meet</b> the acceptance criterion "
              f"(safety factor ≥ {objetivo:g}) for the service load of {carga_N:.0f} N: "
              f"the safety factor of walls and skins is <b>{fos_p:.2f}</b>"
              + (", which means the part fails." if rompe else ".")
              + (f" The infill also starts to be damaged earlier (factor <b>{fos_r_txt}</b>)."
                 if fos_r < fos_p else ""))
    elif reservas:
        f1 = (f"The analysis concludes that the part <b>meets with reservations</b> the acceptance "
              f"criterion (SF ≥ {objetivo:g}) for the service load of {carga_N:.0f} N. "
              + texto_relleno)
    elif al_limite:
        f1 = (f"The analysis concludes that the part <b>meets, but only just</b>, the acceptance "
              f"criterion (SF ≥ {objetivo:g}) for the service load of {carga_N:.0f} N: the "
              f"safety factor is <b>{fos:.2f}</b>, with practically no margin.")
    else:
        f1 = (f"The analysis concludes that the part <b>meets</b> the acceptance criterion "
              f"(SF ≥ {objetivo:g}) for the service load of {carga_N:.0f} N, with a safety "
              f"factor of <b>{fos_txt}</b>.")
    flow += [P(f1),
             P(f"The maximum displacement is <b>{dmax:.2f} mm</b> and the most loaded zone "
               f"(at {cc_txt}) works at <b>{pct:.0f}%</b> of its capacity. The first local failure "
               f"would appear at <b>{rotura_txt}</b>"
               + (f", and that of walls and skins at {carga_paredes_N:.0f} N." if reservas else "."))]
    rec = ("Not suitable; it needs a redesign before use." if not cumple and fos_p < 1.0 else
           "It carries the load but without the required margin; reinforce it (more walls or infill) "
           "or reduce the load before use." if not cumple else
           "Suitable for occasional loads; for repeated or sustained loads, increase the infill."
           if reservas else
           "Suitable but with no margin; reinforce it if the load could be exceeded." if al_limite else
           "Suitable for the intended use.")
    flow += [P(f"<b>Recommendation:</b> {rec} (Details in section 10.) This is the model's estimate: "
               f"a competent engineer should review it and the part should be tested.")]

    # ---------------- 2. OBJETO Y ALCANCE ----------------
    flow += H(2, "Purpose and scope")
    flow += [P(f"The purpose of the study is to assess the structural integrity of the part under the "
               f"given service loads: deformation, stress state, support reactions, safety factor "
               f"against failure and most likely failure mode. The <b>acceptance criterion</b> is a "
               f"minimum safety factor of <b>{objetivo:g}</b>. The scope is limited to the load case "
               f"in section 4; it does not cover fatigue, impact, creep or thermal effects unless "
               f"stated.")]

    # ---------------- 3. DESCRIPCIÓN ----------------
    flow += H(3, "Part and model description")
    bbox = modelo.get("part_bbox_mm", [0, 0, 0])
    flow += [P("The model represents the part <b>as printed</b>: the geometry comes from its STL "
               "and the actual internal structure (walls, infill and bead directions) is read from "
               "the G-code. Stiffness and strength therefore follow the real anisotropy of the part, "
               "not that of an ideal solid."),
             tabla_kv([("Size (X×Y×Z)", f"{bbox[0]} × {bbox[1]} × {bbox[2]} mm"),
                       ("Infill pattern", solver.get("infill_pattern", "—")),
                       ("Material", datos["nombre_material"])], E)]

    # ---------------- 4. CASO DE CARGA ----------------
    flow += H(4, "Boundary conditions and load case") + [
             P("Supports are shown in blue and applied loads as red arrows.")]
    if pngs.get("setup"):
        flow += [imagen(pngs["setup"], ancho_mm=135),
                 cap("Analysis model: supports and loads."), Spacer(1, 4)]
    if carga.get("supports"):
        flow += [Paragraph("Supports", E["h2"]),
                 tabla_datos([[a["name"], _loc(a), a["joint_type"]]
                              for a in carga["supports"]],
                             [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.46, ANCHO_UTIL * 0.26],
                             ["Support", "Location", "Joint type"], E)]
    if carga.get("loads"):
        flow += [Spacer(1, 4), Paragraph("Applied loads", E["h2"]),
                 tabla_datos([[f["name"], _loc(f),
                               "(" + ", ".join(f"{v:.0f}" for v in f["vector_N"]) + ")",
                               f"{f['magnitude_N']:.0f}", f"{f['pressure_MPa']:.2f}"]
                              for f in carga["loads"]],
                             [ANCHO_UTIL * 0.18, ANCHO_UTIL * 0.40, ANCHO_UTIL * 0.18,
                              ANCHO_UTIL * 0.12, ANCHO_UTIL * 0.12],
                             ["Load", "Location", "Vector (N)", "Magnitude (N)", "Pressure (MPa)"], E)]

    # ---------------- 5. MALLA ----------------
    flow += H(5, "Mesh and model quality") + [
             tabla_kv([("Finite element type", modelo.get("element_type", "—")),
                       ("Number of elements", f"{modelo.get('n_elements', 0):,}"),
                       ("Mean element size", f"{modelo.get('element_size_mm', 0)} mm"),
                       ("Solution method", solver.get("method", "—"))], E)]
    if pngs.get("mesh"):
        flow += [Spacer(1, 4), imagen(pngs["mesh"], ancho_mm=130),
                 cap("Finite element mesh used in the analysis.")]

    # Convergencia de malla (solo si hay estudio para ESTA pieza)
    conv = datos.get("convergencia")
    if conv and conv.get("series"):
        serie = conv["series"]
        trabajo = serie[len(serie) // 2] if len(serie) >= 2 else serie[-1]
        err_trab = trabajo.get("error_vs_finest_pct", 0.0)
        if err_trab <= 12.0:
            txt_conv = (f"To make sure the result does not depend on the mesh size, the model was "
                        f"solved with progressively finer meshes (from "
                        f"{serie[0]['n_elements']} to {serie[-1]['n_elements']} elements). The "
                        f"global displacement converges: the working mesh is within "
                        f"<b>{err_trab:.1f}%</b> of a much finer mesh, so the solution is practically "
                        f"mesh-independent.")
        else:
            txt_conv = (f"The model was solved with meshes of {serie[0]['n_elements']} to "
                        f"{serie[-1]['n_elements']} elements. <b>WARNING:</b> the displacement still "
                        f"CHANGES noticeably with the mesh (the working mesh differs by "
                        f"<b>{err_trab:.1f}%</b> from the finest), so treat the result with caution: "
                        f"refine the mesh, or check the load definition if it is very localised.")
        bloque = [Paragraph("Mesh convergence", E["h2"]), P(txt_conv),
                  tabla_datos([[f"{s['n_elements']:,}", f"{s['size_mm']:.2f}",
                                f"{s['displacement_mm']:.3f}", f"{s.get('error_vs_finest_pct', 0):.1f} %"]
                               for s in serie],
                              [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.24, ANCHO_UTIL * 0.26, ANCHO_UTIL * 0.22],
                              ["Elements", "Size (mm)", "Displ. (mm)", "Δ vs finest mesh"], E)]
        if conv.get("png"):
            bloque += [Spacer(1, 3 * mm), imagen(conv["png"], ancho_mm=150),
                       cap("Displacement convergence with mesh refinement.")]
        flow += [KeepTogether(bloque)]

    doble = datos.get("mesh_check")
    if doble and doble.get("ok"):
        flow += [KeepTogether([Paragraph("Mesh check", E["h2"]), P(
            f"The analysis was repeated with a coarser mesh (edges ×1.5, {doble['tets_coarse']:,} elements instead "
            f"of {doble['tets_fine']:,}). The displacement changes by <b>{doble['displacement_change_pct']:.1f} %</b> "
            f"and the safety factor by <b>{doble['fos_change_pct']:.1f} %</b>.")])]

    flow += [Spacer(1, 3), P("The numerical method and quality checks are detailed in appendix A3.", "nota")]

    # ---------------- 6. RESULTADOS ----------------
    flow += [PageBreak()] + H(6, "Results and interpretation")
    vm = stats.get("von_mises_MPa", {})

    flow += [KeepTogether([
        Paragraph("6.1  Displacements", E["h2"]),
        P(f"The maximum displacement is <b>{dmax:.2f} mm</b>"
          + (", shown on the deformed part (exaggerated scale) in isometric and top views."
             if pngs.get("desp_iso") else ". The 3D views are missing because this computer could not "
             "draw them; open the results file in ParaView to see the fields.")),
        *vistas(pngs.get("desp_iso"), pngs.get("desp_top"),
                "Total displacement (mm): isometric and top views."),
        Spacer(1, 6 * mm)])]

    flow += [KeepTogether([
        Paragraph("6.2  Stress state (Von Mises)", E["h2"]),
        P(f"The equivalent Von Mises stress reaches <b>{vm.get('max', 0)} MPa</b> "
          f"(mean {vm.get('mean', 0)} MPa). The histogram shows which fraction of the volume "
          f"works at each stress level. It is the stress in the material at each element's strain. "
          f"The safety factor is not taken from the peak of one element: it is averaged over "
          f"{res.get('critical_radius_mm', 1.0):.1f} mm, outside the {res.get('support_radius_mm', 3.0):.1f} mm "
          f"zone next to the ideal supports."),
        *vistas(pngs.get("vm_iso"), pngs.get("vm_top"),
                "Von Mises stress (MPa): isometric and top views.")])]
    if pngs.get("hist"):
        flow += [KeepTogether([Spacer(1, 3 * mm), imagen(pngs["hist"], ancho_mm=150),
                               cap("Volume by stress level."), Spacer(1, 6 * mm)])]

    txt_tw = ((f"The safety factor of the critical zone, at {cc_txt}, is <b>{fos_txt}</b>: above 1, so "
               f"<b>no failure is expected</b>. If the load were exceeded, failure would start by "
               f"<b>{modo}</b>.") if fos >= 1.0 else
              (f"The safety factor of the critical zone, at {cc_txt}, is <b>{fos_txt}</b> (below 1): "
               f"<b>{modo}</b> is expected in that zone.")) + (" " + texto_relleno if reservas else "")
    flow += [KeepTogether([Paragraph("6.3  Failure index and critical zone", E["h2"]), P(txt_tw),
                           *vistas(pngs.get("tw_iso"), pngs.get("tw_top"),
                                   "Tsai-Wu index (scale clipped at p99; red = most loaded zone). "
                                   "The actual margin is given by the safety factor.")])]
    if pngs.get("tw_det"):
        flow += [KeepTogether([Spacer(1, 4 * mm), imagen(pngs["tw_det"], ancho_mm=120),
                               cap("Detail of the critical zone (point marked in red)."),
                               Spacer(1, 6 * mm)])]

    bloque_reac = [Paragraph("6.4  Support reactions", E["h2"]),
                   P("Reaction forces the part transmits to its supports under the applied load. "
                     "They are the starting point to size bolts, adhesives or brackets.")]
    if uniones:
        filas = [[u.get("support", "—"),
                  f"{u.get('reaction_N', {}).get('Fx', 0):.1f}",
                  f"{u.get('reaction_N', {}).get('Fy', 0):.1f}",
                  f"{u.get('reaction_N', {}).get('Fz', 0):.1f}",
                  f"{u.get('reaction_N', {}).get('Total', 0):.1f}",
                  f"{u.get('area_mm2', 0):.1f}"] for u in uniones]
        bloque_reac.append(tabla_datos(filas,
                           [ANCHO_UTIL * 0.28, ANCHO_UTIL * 0.14, ANCHO_UTIL * 0.14,
                            ANCHO_UTIL * 0.14, ANCHO_UTIL * 0.16, ANCHO_UTIL * 0.14],
                           ["Support", "Fx (N)", "Fy (N)", "Fz (N)", "|F| (N)", "Area (mm²)"], E))
    else:
        bloque_reac.append(P("No supports with a reportable reaction were defined."))
    flow += [KeepTogether(bloque_reac)]

    # ---------------- 7. EVALUACIÓN DE SEGURIDAD ----------------
    flow += H(7, "Safety assessment")
    flow += [tabla_kv([("Acceptance criterion", f"Safety factor ≥ {objetivo:g}"),
                       ("Safety factor (minimum)", fos_txt),
                       ("  in walls and skins", fos_p_txt),
                       ("  in the infill", fos_r_txt),
                       ("Applied service load", f"{carga_N:.0f} N"),
                       ("Load at first local failure", rotura_txt),
                       ("Failure mode " + ("(potential)" if not rompe else ""), modo)],
                      E, resaltar=1)]
    flow += [KeepTogether([
        Spacer(1, 3),
        P("The load–displacement curve sums up the available margin: the response is linear up to "
          "the onset of failure, marked in red."),
        imagen(pngs.get("carga_despl"), ancho_mm=150),
        cap("Load against displacement, with the service point and the estimated failure.")])] \
        if pngs.get("carga_despl") else []

    # ---------------- 8. FABRICACIÓN ----------------
    flow += H(8, "Manufacturing (mass and print time)") + [
             tabla_kv([("Part mass", f"{fab['mass_g']} g  ({fab['volume_cm3']} cm³)"),
                       ("Print time", fab["time_text"]),
                       ("Source", fab["data_source"])], E)]

    # ---------------- 9. LIMITACIONES ----------------
    flow += H(9, "Limitations and validity") + [
             P("The results are valid within the assumptions of the analysis: "
               "(i) linear elastic behaviour (no yielding and no behaviour after the onset of "
               "failure is modelled); (ii) small strains; (iii) static loads, no fatigue or impact; "
               "(iv) supports idealised as rigid on the given surfaces; and (v) the part printed "
               "with the print settings in its G-code.")]
    if not modelo.get("calibrated_material", False):
        flow += [P("<b>Uncalibrated material.</b> The strengths come from the literature, not from the "
                   "filament and printer used. Against published tests from two laboratories, stiffness "
                   "is predicted within ±6 % in 10 of 13 coupons, but the failure load came out between 57 % and 120 % of the "
                   "measured one, depending on filament and printer. The safety factor in this report is "
                   "indicative and may be up to 20 % optimistic. To use it as a design value, calibrate "
                   "the material with 3-5 tensile coupons of the same filament on the same printer.")]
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
    flow += H(10, "Conclusions and recommendations")
    if not cumple:
        flow += [P(f"The finite element analysis of the part <b>{datos['nombre_pieza']}</b> under a "
                   f"service load of {carga_N:.0f} N concludes that it <b>does not meet</b> the acceptance "
                   f"criterion (safety factor ≥ {objetivo:g}): the minimum factor of walls and skins is "
                   f"{fos_p:.2f}" + (", which means the part fails." if rompe else ".") +
                   f" The maximum displacement is {dmax:.2f} mm."),
                 P(f"The critical zone is at {cc_txt}, with failure by <b>{modo}</b>. The first local "
                   f"failure would appear at {rotura_N:.0f} N, against the {carga_N:.0f} N service load."),
                 P("<b>Recommendations:</b> reinforce the critical zone (higher infill density or more "
                   "perimeters, or reorient the print to align the beads with the load), smooth the "
                   "geometry to reduce stress concentrations, or limit the service load below the "
                   "allowable one. Repeat the analysis after the redesign.")]
    else:
        cierre = ("suitable with reservations" if reservas else
                  "suitable, although it works very close to its limit" if al_limite else "suitable for the intended use")
        flow += [P(f"The finite element analysis of the part <b>{datos['nombre_pieza']}</b> under a "
                   f"service load of {carga_N:.0f} N concludes that it is <b>{cierre}</b>: it meets "
                   f"the acceptance criterion (safety factor ≥ {objetivo:g}) in walls and skins with "
                   f"{fos_p_txt}, and its maximum displacement is {dmax:.2f} mm."),
                 P(f"The most loaded zone is at {cc_txt}, working at {pct:.0f}% of its capacity; if the "
                   f"load were exceeded, failure would start by <b>{modo}</b>. The first local failure "
                   f"would appear at {rotura_txt}.")]
        if reservas:
            flow += [P(texto_relleno),
                     P("<b>Recommendations:</b> for repeated or sustained loads, increase the infill "
                       "density or use a stronger pattern and repeat the analysis. For occasional loads "
                       "the model finds the part adequate.")]
        elif al_limite:
            flow += [P("<b>Recommendations:</b> the margin is small: reinforce the critical zone "
                       "(more infill or perimeters) or confirm that the real load will not exceed the "
                       "service load.")]
        else:
            flow += [P("<b>Recommendations:</b> for the analysed case the model finds the part adequate; "
                       "confirm it with a test before relying on it. To save weight or print time, there "
                       "is margin to remove material from the least loaded zones; check it with a new "
                       "analysis.")]

    # ---------------- 11. ANEXOS ----------------
    flow += [PageBreak()] + H(11, "Appendices") + [
             Paragraph("A1. Numerical results", E["h2"]),
             tabla_datos([
                 ["Max displacement", f"{dmax:.4f} mm"],
                 ["Tsai-Wu max / structural p99",
                  f"{tw:.3f} / {res.get('tsai_wu_index_p99', 0):.3f}"],
                 ["Von Mises max / mean / min",
                  f"{vm.get('max', 0)} / {vm.get('mean', 0)} / {vm.get('min', 0)} MPa"],
                 ["Von Mises structural p99", f"{res.get('von_mises_p99_MPa', 0)} MPa"],
                 ["Minimum safety factor", fos_txt],
                 ["  in walls and skins", f"{res.get('safety_factor_walls_skins', '—')}"],
                 ["  in the infill (first internal damage)", f"{res.get('safety_factor_infill', '—')}"],
                 ["Hashin bead rupture (critical)", f"{h.get('hashin_bead_fracture', 0)}"],
                 ["Hashin delamination (critical)", f"{h.get('hashin_layer_separation', 0)}"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Quantity", "Value"], E),
             Spacer(1, 6), Paragraph("A2. Numerical model data", E["h2"]),
             tabla_datos([
                 ["Elements", f"{modelo.get('n_elements', 0)}"],
                 ["Element type", modelo.get("element_type", "—")],
                 ["Element size", f"{modelo.get('element_size_mm', 0)} mm"],
                 ["Internal structure registration (deviation)",
                  f"{modelo.get('stl_gcode_alignment', {}).get('mean_error_mm', 0)} mm"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Parameter", "Value"], E)]

    # A3 — Método numérico y control de calidad (enriquecido)
    tol = solver.get("rtol")
    tol_txt = f"{tol:.0e}".replace("e-0", "e-") if tol else "—"
    iters = solver.get("cg_iterations")
    flow += [Spacer(1, 6), Paragraph("A3. Numerical method and quality checks", E["h2"]),
             tabla_datos([
                 ["Formulation", solver.get("formulation", "Finite elements (Galerkin)")],
                 ["Element", modelo.get("element_type", "—")],
                 ["Solution scheme", solver.get("method", "—")
                  + (f" — {iters} iterations" if iters else "")],
                 ["Preconditioner", solver.get("preconditioner", "—")],
                 ["Convergence tolerance (relative)", tol_txt],
                 ["Engine verification",
                  "Checked against analytical solutions (tension, bending, rotation, thermal)"],
                 ["Engine version", f"LAMINAX {rep.get('engine', {}).get('version', '—')}"],
                 ["Input fingerprint (SHA1)",
                  " · ".join(f"{k}: {v}" for k, v in
                             rep.get('engine', {}).get('input_hashes', {}).items()) or "—"],
             ], [ANCHO_UTIL * 0.42, ANCHO_UTIL * 0.58], ["Item", "Detail"], E)]
    flow += [Spacer(1, 4), P("Global equilibrium check (the resultant of the reactions must equal the "
                             "applied load, Newton's third law):", "nota"),
             tabla_datos([
                 ["Applied load", f"{equi.get('applied_load_N', 0):.2f} N"],
                 ["Total reaction", f"{equi.get('total_reaction_N', 0):.2f} N"],
                 ["Relative equilibrium error", f"{equi.get('relative_error_pct', 0):.3f} %"],
             ], [ANCHO_UTIL * 0.55, ANCHO_UTIL * 0.45], ["Check", "Value"], E)]
    flow += [Spacer(1, 6), P("Mass and time source: " + fab["data_source"] +
                             ". Computed with LAMINAX (orthotropic FEA engine, dolfinx 0.10).",
                             "nota")]

    doc = DocLaminax(pdf_path, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                     topMargin=20 * mm, bottomMargin=18 * mm,
                     title=f"{ident['project']} — LAMINAX report",
                     author=ident["engineer"] if ident["engineer"] != "—" else "LAMINAX")
    frame = Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="main")
    doc.addPageTemplates([PageTemplate(id="all", frames=[frame], onPage=_hazte_cab_pie(ident))])
    # multiBuild: dos pasadas para que el índice conozca los números de página.
    doc.multiBuild(flow, canvasmaker=CanvasNumerado)
    return pdf_path


# =============================================================================
# 5. ORQUESTACIÓN
# =============================================================================
def main():
    ap = argparse.ArgumentParser(description="LAMINAX - PDF report (step 3)")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="materials/pla.json")
    args = ap.parse_args()

    with open(args.config) as f:
        config = json.load(f)
    with open(args.mat) as f:
        material = json.load(f)

    arch = config["files"]
    out_dir = os.path.dirname(arch.get("output_report", "RESULTADOS/x")) or "RESULTADOS"
    render_dir = os.path.join(out_dir, "render")   # imágenes intermedias en su subcarpeta (orden)
    os.makedirs(render_dir, exist_ok=True)
    print("LAMINAX — step 3: PDF report")

    with open(arch["output_report"]) as f:
        reporte = json.load(f)
    vtu = os.path.join(out_dir, "results.vtu")
    if not os.path.exists(vtu):
        raise SystemExit(f"✗ {vtu} does not exist. Run solve.py first.")
    grid = pv.read(vtu)
    if isinstance(grid, pv.MultiBlock):
        grid = grid.combine()

    cc = reporte.get("critical_point_analysis", {}).get("coordinates_xyz_mm")
    crit = [cc.get("X", 0), cc.get("Y", 0), cc.get("Z", 0)] if cc else None
    cargas = reporte.get("load_case", {})

    if puede_dibujar():
        print("   Rendering 3D views...")
        pngs = renderizar(grid, render_dir, crit=crit,
                          anclajes=cargas.get("supports", []), fuerzas=cargas.get("loads", []))
    else:
        print("   ⚠ This computer cannot draw 3D views without a screen: the report goes without them. "
              "On Ubuntu or Debian: sudo apt install libosmesa6")
        pngs = {}

    print("   Drawing charts...")
    res = reporte.get("results", {})
    vmst = reporte.get("field_statistics", {}).get("von_mises_MPa", {})
    try:
        pngs["hist"] = grafica_histograma(grid, os.path.join(render_dir, "chart_histogram.png"),
                                          res.get("von_mises_p99_MPa", 0),
                                          vmst.get("max", 0))
    except Exception as e:
        print(f"      (warning: histogram not drawn: {e})")
    try:
        pngs["carga_despl"] = grafica_carga_despl(
            os.path.join(render_dir, "chart_load_displacement.png"),
            res.get("max_displacement_mm", 0),
            reporte.get("equilibrium_check", {}).get("applied_load_N", 0),
            res.get("safety_factor_min", 1.0))
    except Exception as e:
        print(f"      (warning: load-displacement curve not drawn: {e})")

    # Estudio de convergencia (solo si existe y corresponde a esta misma pieza)
    conv = None
    conv_path = os.path.join(out_dir, "convergence.json")
    pieza_stl = os.path.basename(arch.get("input_stl", ""))
    if os.path.exists(conv_path):
        with open(conv_path) as f:
            cj = json.load(f)
        # Consistencia: la convergencia debe corresponder a ESTA pieza Y a este caso (su
        # desplazamiento de referencia debe parecerse al del reporte). Si no, está rancia
        # (de otro config/estado) y se omite para no mostrar datos contradictorios.
        d_rep = reporte.get("results", {}).get("max_displacement_mm", 0.0)
        d_ref = cj.get("reference_displacement_mm", 0.0)
        consistente = d_rep > 0 and d_ref > 0 and abs(d_ref - d_rep) <= 0.5 * d_rep
        if cj.get("part") == pieza_stl and cj.get("series") and consistente:
            print("   Adding the mesh convergence study...")
            cj["png"] = grafica_convergencia(cj["series"], os.path.join(render_dir, "chart_convergence.png"))
            conv = cj
        elif cj.get("part") == pieza_stl and not consistente:
            print(f"   (convergence.json does not match this case: ref {d_ref} vs report "
                  f"{d_rep} mm; left out. Run convergence.py again for this config.)")
        else:
            print("   (convergence.json is for another part; left out)")

    mesh_check = None
    if conv is None and os.path.exists(os.path.join(out_dir, "mesh_convergence.json")):
        with open(os.path.join(out_dir, "mesh_convergence.json")) as f:
            mesh_check = json.load(f)

    print("   Mass and print time...")
    fab = peso_coste_tiempo(arch["input_gcode"], material, config)

    inf = config.get("report", {})
    identidad = {
        "project": inf.get("project") or "Structural analysis of an FDM part",
        "engineer": inf.get("engineer") or "—",
        "target_fos": inf.get("target_fos", 1.0),
        "fecha": datetime.date.today().isoformat(),
    }
    pdf_path = arch.get("output_pdf", os.path.join(out_dir, "report.pdf"))
    print("   Laying out the document...")
    construir_pdf(pdf_path, {
        "reporte": reporte, "manufacturing": fab, "pngs": pngs, "identidad": identidad,
        "convergencia": conv,
        "mesh_check": mesh_check,
        "nombre_pieza": os.path.basename(arch.get("input_stl", "—")),
        "nombre_material": material.get("name", os.path.basename(args.mat)),
    })
    print(f"✓ Report written: {pdf_path}")


if __name__ == "__main__":
    main()
