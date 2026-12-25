"""Imágenes del README, hechas con resultados reales del ejemplo shelf_bracket.

    python docs/images/make_images.py            # calcula lo que falte (~2 min) y dibuja todo
    python docs/images/make_images.py hero       # solo una: hero, steps, solid, accuracy, social

La captura de la interfaz (interface.png) se hace a mano con `python laminax.py gui`."""
import json
import os
import subprocess
import sys

import numpy as np
import pyvista as pv
from matplotlib.colors import LinearSegmentedColormap
from PIL import Image, ImageDraw, ImageFont

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(os.path.dirname(AQUI))
sys.path.insert(0, RAIZ)
from gcode import read_gcode_path_dense  # noqa: E402

EJEMPLO = os.path.join(RAIZ, "examples", "shelf_bracket")
TRABAJO = os.path.join(os.environ.get("LAMINAX_WORKDIR", os.path.join(RAIZ, ".work")), "projects")
FONDO, TINTA, TENUE = "#0B1F24", "#F2F6F6", "#9DB4B8"
FASES = {1: ("Walls", "#D9822B"), 2: ("Skins", "#2A9DA8"), 3: ("Infill", "#CFE3E4")}
MAPA = LinearSegmentedColormap.from_list("laminax", ["#1C5560", "#2A9DA8", "#CFE3E4", "#F0B45C", "#E2711D", "#B3261E"])
CAMARA = [(135, -75, 105), (22, 30, 24), (0, 0, 1)]
F_APLICADA = 150


# ---------------------------------------------------------------- datos
def resultado(nombre):
    """Carpeta del caso; si no está calculado lo calcula. 'solid' es la misma pieza tratada como maciza."""
    carpeta = os.path.join(TRABAJO, "readme_" + nombre)
    if not os.path.exists(os.path.join(carpeta, "results_report.json")):
        with open(os.path.join(EJEMPLO, "shelf_bracket.laminax.json")) as f:
            p = json.load(f)
        p["name"] = "readme_" + nombre
        p["geometry"]["stl"] = os.path.join(EJEMPLO, "shelf_bracket.stl")
        p["print"]["gcode"] = os.path.join(EJEMPLO, "shelf_bracket.gcode")
        p["print"]["treat_as_solid"] = nombre == "solid"
        os.makedirs(TRABAJO, exist_ok=True)
        ruta = os.path.join(TRABAJO, f"readme_{nombre}.laminax.json")
        with open(ruta, "w") as f:
            json.dump(p, f, indent=2)
        subprocess.run([sys.executable, os.path.join(RAIZ, "laminax.py"), "run", ruta], check=True)
    malla = pv.read(os.path.join(carpeta, "results.vtu"))
    with open(os.path.join(carpeta, "results_report.json")) as f:
        return malla, json.load(f)["results"]


def trayectorias():
    p = read_gcode_path_dense(os.path.join(EJEMPLO, "shelf_bracket.gcode"), resolution=0.3)
    p[:, :2] -= p[:, :2].min(axis=0) - 0.22          # del plato al sistema del STL
    p[:, 2] -= 0.1
    return p


def lineas(p):
    seguidos = (np.linalg.norm(np.diff(p[:, :3], axis=0), axis=1) < 0.31) & (p[1:, 3] == p[:-1, 3])
    for t in FASES:
        i = np.nonzero(seguidos & (p[:-1, 3] == t))[0]
        if len(i):
            yield t, pv.PolyData(p[:, :3], lines=np.c_[np.full(len(i), 2), i, i + 1].ravel())


# ---------------------------------------------------------------- dibujo
def escena(tam, dibujar, zoom=1.0, fondo=FONDO, centro=None):
    pl = pv.Plotter(off_screen=True, window_size=[2 * t for t in tam])
    pl.set_background(fondo)
    dibujar(pl)
    pos, foco, arriba = CAMARA
    if centro:
        d = np.subtract(centro, foco)
        pos, foco = tuple(np.add(pos, d)), centro
    pl.camera_position = [pos, foco, arriba]
    pl.camera.zoom(zoom)
    img = Image.fromarray(pl.screenshot(None, return_img=True))
    pl.close()
    return img.resize(tam, Image.LANCZOS)


def pon_trayectorias(p, ancho):
    def f(pl):
        for t, m in lineas(p):
            pl.add_mesh(m, color=FASES[t][1], render_lines_as_tubes=True, line_width=ancho, specular=0.2)
    return f


def pon_campo(malla, campo, lim, parte=1.0, escala=0.0, flechas=False):
    m = malla.copy()
    m["v"] = m.cell_data_to_point_data()[campo] * parte
    if escala:
        m = m.warp_by_vector("Displacement_mm", factor=escala * parte)
    sup = m.extract_surface(algorithm="dataset_surface").compute_normals(split_vertices=True, feature_angle=35)

    def f(pl):
        pl.add_mesh(sup, scalars="v", cmap=MAPA, clim=lim, show_scalar_bar=False, smooth_shading=True,
                    ambient=0.25)
        if flechas and parte > 0:
            largo = 14 * parte
            for y in (12, 48):
                cerca = m.points[np.hypot(m.points[:, 0] - 36, m.points[:, 1] - y) < 2]
                pl.add_mesh(pv.Arrow(start=(36, y, cerca[:, 2].max() + 0.5 + largo), direction=(0, 0, -1),
                                     scale=largo, shaft_radius=0.06, tip_radius=0.15, tip_length=0.4,
                                     shaft_resolution=40, tip_resolution=40), color=TINTA, ambient=0.6)
    return f


def fuente(px, negrita=False, mono=False):
    n = "IBMPlexMono-Medium" if mono else ("IBMPlexSans-SemiBold" if negrita else "IBMPlexSans-Regular")
    return ImageFont.truetype(os.path.join(RAIZ, "assets", "fonts", n + ".ttf"), px)


def leyenda(d, x, y, px):
    for nombre, color in FASES.values():
        d.rounded_rectangle([x, y + px * 0.28, x + px * 0.75, y + px * 1.03], 3, fill=color)
        d.text((x + px * 1.15, y), nombre, font=fuente(px), fill=TINTA)
        y += int(px * 1.6)


def barra(img, x, y, w, h, izq, der, titulo, px):
    g = (MAPA(np.linspace(0, 1, w))[:, :3] * 255).astype(np.uint8)
    img.paste(Image.fromarray(np.repeat(g[None], h, axis=0)), (x, y))
    d = ImageDraw.Draw(img)
    d.text((x, y - px * 1.6), titulo, font=fuente(px), fill=TENUE)
    d.text((x, y + h + 4), izq, font=fuente(px), fill=TENUE)
    d.text((x + w, y + h + 4), der, font=fuente(px), fill=TENUE, anchor="ra")


# ---------------------------------------------------------------- las imágenes
def hero():
    W, H = 960, 520
    p, (malla, r), (_, rs) = trayectorias(), resultado("printed"), resultado("solid")
    capas = np.unique(np.round(p[:, 2], 3))
    n1, n2 = 34, 16
    cuadros, tiempos = [], []

    def cuadro(img3d, paso, titulo, lineas_txt, ms, extra=None):
        img = Image.new("RGB", (W, H), FONDO)
        img.paste(img3d, (W - img3d.width, 0))
        d = ImageDraw.Draw(img)
        d.text((44, 60), paso, font=fuente(17, mono=True), fill="#E8A04E")
        d.multiline_text((44, 88), titulo, font=fuente(34, True), fill=TINTA, spacing=6)
        d.multiline_text((44, 196), lineas_txt, font=fuente(18), fill=TENUE, spacing=8)
        if extra:
            extra(img, d)
        cuadros.append(img)
        tiempos.append(ms)

    tam = (620, H)
    for k in range(1, n1 + 1):
        n = int(round(len(capas) * k / n1))
        img = escena(tam, pon_trayectorias(p[p[:, 2] <= capas[n - 1] + 1e-3], 5), 0.97)
        cuadro(img, "1 / 3", "Read the G-code", f"Every bead the printer lays.\nLayer {n} of {len(capas)}",
               1100 if k == n1 else 70, lambda im, d: leyenda(d, 44, 290, 18))
    for k in range(n2 + 1):
        a = k / n2
        img = escena(tam, pon_campo(malla, "Von_Mises_MPa", (0, 24), a, 2.0, True), 0.97)
        cuadro(img, "2 / 3", "Solve the part\nas printed", f"\nLoad: {F_APLICADA * a:.0f} N\nDeformation shown x2",
               700 if k in (0, n2) else 70,
               lambda im, d: barra(im, 44, 390, 220, 12, "0", "24 MPa", "Von Mises stress", 15))
    ultimo = img

    def veredicto(im, d):
        for y, txt, val, c in ((206, "LAMINAX, from the G-code", r["estimated_failure_load_N"], "#E8A04E"),
                               (316, "The same part as a solid block", rs["estimated_failure_load_N"], TENUE)):
            d.text((44, y), txt, font=fuente(18), fill=TENUE)
            d.text((44, y + 24), f"{val:.0f} N", font=fuente(50, True), fill=c)
        d.text((44, 440), "Generic PLA from the literature", font=fuente(14), fill=TENUE)
    cuadro(ultimo, "3 / 3", "When does it\nstart to fail?", "", 4200, veredicto)

    # Una sola paleta para toda la animación: sin parpadeo y con archivos pequeños.
    muestra = Image.new("RGB", (W, H * 4))
    for i, k in enumerate((n1 // 2, n1 - 1, n1 + n2, len(cuadros) - 1)):
        muestra.paste(cuadros[k], (0, H * i))
    pal = muestra.quantize(200, method=Image.Quantize.MEDIANCUT)
    q = [c.quantize(palette=pal, dither=Image.Dither.NONE) for c in cuadros]
    q[0].save(os.path.join(AQUI, "hero.gif"), save_all=True, append_images=q[1:], duration=tiempos, loop=0,
              optimize=True, disposal=1)


def steps():
    W, H, L = 1600, 470, 400
    p, (malla, _) = trayectorias(), resultado("printed")
    corte = 26.0
    fr = np.stack([malla[k] for k in ("Wall_Fraction", "Skin_Fraction", "Infill_Fraction")], axis=1)
    m = malla.copy()
    m["fase"] = fr.argmax(axis=1).astype(float)
    medio = m.clip("z", origin=(0, 0, corte))
    stl = pv.read(os.path.join(EJEMPLO, "shelf_bracket.stl"))
    paneles = [
        ("1  Your STL", "The shape, and nothing about the inside", lambda pl: pl.add_mesh(stl, color="#8FA9AE")),
        ("2  Its G-code", "Walls, skins and infill, bead by bead", pon_trayectorias(p[p[:, 2] < corte], 4)),
        ("3  Material map", "Each element gets the material laid there",
         lambda pl: pl.add_mesh(medio.extract_surface(algorithm="dataset_surface"), scalars="fase", show_scalar_bar=False, clim=(0, 2),
                                cmap=[FASES[t][1] for t in FASES])),
        ("4  Results", "Stress, deflection, safety factor", pon_campo(malla, "Von_Mises_MPa", (0, 24), 1.0, 2.0)),
    ]
    img = Image.new("RGB", (W, H), FONDO)
    d = ImageDraw.Draw(img)
    for i, (t, s, f) in enumerate(paneles):
        img.paste(escena((L, 350), f, 1.0), (i * L, 105))
        d.text((i * L + 28, 28), t, font=fuente(25, True), fill=TINTA)
        d.text((i * L + 28, 64), s, font=fuente(17), fill=TENUE)
    img.save(os.path.join(AQUI, "steps.png"), optimize=True)


def solid():
    W, H = 1400, 640
    img = Image.new("RGB", (W, H), FONDO)
    d = ImageDraw.Draw(img)
    for i, (n, t) in enumerate((("solid", "As a solid block"), ("printed", "As printed, from its G-code"))):
        malla, r = resultado(n)
        img.paste(escena((430, 540), pon_campo(malla, "Tsai_Wu", (0, 0.6), 1.0, 2.0), 0.76), (i * 700, 90))
        x = i * 700
        d.text((x + 40, 34), t, font=fuente(30, True), fill=TINTA)
        for j, (v, s) in enumerate(((f"{r['estimated_failure_load_N']:.0f} N", "estimated failure load"),
                                    (f"{r['safety_factor_min']:.2f}", f"safety factor at {F_APLICADA} N"),
                                    (f"{r['max_displacement_mm']:.1f} mm", "max. deflection"))):
            d.text((x + 440, 150 + j * 112), v, font=fuente(46, True), fill="#E8A04E" if i else TINTA)
            d.text((x + 440, 206 + j * 112), s, font=fuente(18), fill=TENUE)
    d.line([(700, 40), (700, H - 40)], fill="#24444B", width=2)
    barra(img, 1140, 580, 220, 12, "0", "0.6", "Failure index (1 = fails)", 15)
    img.save(os.path.join(AQUI, "solid_vs_printed.png"), optimize=True)


def accuracy():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    for n in ("Regular", "SemiBold"):
        fm.fontManager.addfont(os.path.join(RAIZ, "assets", "fonts", f"IBMPlexSans-{n}.ttf"))
    plt.rcParams.update({"font.family": "IBM Plex Sans", "font.size": 12, "text.color": TINTA,
                         "axes.labelcolor": TENUE, "xtick.color": TENUE, "ytick.color": TENUE})
    with open(os.path.join(RAIZ, "validation", "results_literature.json")) as f:
        filas = json.load(f)["rows"]
    fig, ax = plt.subplots(figsize=(8, 5.6), facecolor=FONDO)
    ax.set_facecolor(FONDO)
    x = np.array([1.75, 2.9])
    ax.fill_between(x, x * 0.94, x * 1.06, color="#17363D", lw=0)
    ax.plot(x, x, color=TENUE, lw=1)
    ax.text(2.30, 2.50, "within ±6 %", color=TENUE, ha="right")
    for s, nombre, c, mk in (("G20", "Newcastle, PLA", "#D9822B", "o"), ("P21a", "Sarajevo, Tough PLA", "#12A0A6", "s"),
                             ("P21b", "Sarajevo, second study", "#9085E9", "^")):
        q = [f for f in filas if f["source"] == s]
        ax.scatter([f["E_measured"] for f in q], [f["E_pred"] for f in q], s=95, c=c, marker=mk,
                   edgecolors=FONDO, linewidths=1.5, label=nombre, zorder=3)
    ax.set(xlim=(1.8, 2.85), ylim=(1.75, 2.85), xlabel="Measured in the lab (GPa)", ylabel="LAMINAX (GPa)")
    ax.set_title("Tensile stiffness of 13 published specimens", loc="left", fontsize=15, weight="semibold", pad=12)
    ax.grid(color="#17363D", lw=0.8)
    ax.set_axisbelow(True)
    for b in ax.spines.values():
        b.set_visible(False)
    ax.tick_params(length=0)
    ax.legend(loc="lower right", frameon=False)
    fig.tight_layout()
    fig.savefig(os.path.join(AQUI, "accuracy.png"), dpi=140, facecolor=FONDO)


def social():
    W, H = 1280, 640
    p = trayectorias()
    img = Image.new("RGB", (W, H), FONDO)
    img.paste(escena((720, H), pon_trayectorias(p[p[:, 2] < 34], 7), 0.95), (W - 720, 0))
    logo = Image.open(os.path.join(RAIZ, "assets", "logo_white.png")).convert("RGBA").resize((96, 96))
    img.paste(logo, (60, 80), logo)
    d = ImageDraw.Draw(img)
    d.text((64, 200), "LAMINAX", font=fuente(76, True), fill=TINTA)
    d.multiline_text((66, 318), "Will your 3D print hold?\nStructural analysis from\nthe G-code you print.",
                     font=fuente(34), fill="#C9D8DA", spacing=10)
    d.text((66, 520), "Open source  ·  runs on your computer", font=fuente(22), fill="#E8A04E")
    img.save(os.path.join(AQUI, "social_preview.png"), optimize=True)


if __name__ == "__main__":
    todas = {"hero": hero, "steps": steps, "solid": solid, "accuracy": accuracy, "social": social}
    for n in sys.argv[1:] or todas:
        todas[n]()
        print("✓", n)
