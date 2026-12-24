"""
Builds the example parts from scratch: geometry (gmsh, OpenCASCADE kernel) -> STL -> G-code.

Everything here is generated, so the examples can be shared under the same MIT licence as the code.
Run it again to regenerate them (needs gmsh, and CuraEngine and/or OrcaSlicer for the G-code):

    python examples/make_examples.py            # all parts
    python examples/make_examples.py --stl-only # geometry only

Parts (mm, Z up as printed):
  shelf_bracket   L bracket with a gusset: wall plate with two screw holes, shelf arm with one.
  wall_hook       J hook on a wall plate with two screw holes, printed lying on its profile.
  lever_arm       tapered cantilever lever with an 8 mm bolt hole, printed flat.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))


def _nuevo(nombre):
    import gmsh
    if gmsh.isInitialized():
        gmsh.finalize()
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add(nombre)
    return gmsh.model.occ


def _exportar(ruta, tam=1.5):
    """Superficie triangulada fina y fiel (las aristas vivas se conservan) en STL binario."""
    import gmsh
    gmsh.model.occ.synchronize()
    gmsh.option.setNumber("Mesh.MeshSizeMax", tam)
    gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 24)
    gmsh.option.setNumber("Mesh.Binary", 1)
    gmsh.model.mesh.generate(2)
    gmsh.write(ruta)
    gmsh.finalize()


def shelf_bracket(ruta):
    """Escuadra de 60 mm de ancho: brazo de 45 mm, pared de 55 mm, 5 mm de espesor, refuerzo de 4 mm.
    Pared en x = 0..5 (plano YZ), brazo en z = 0..5 (plano XY): se imprime de pie sobre el brazo, así
    que la pared queda con las capas horizontales (su punto débil). Las tres medidas son distintas a
    propósito: si dos coinciden, el alineado STL<->G-code ve dos orientaciones igual de buenas."""
    occ = _nuevo("shelf_bracket")
    ancho, largo, alto, e = 60.0, 45.0, 55.0, 5.0
    pared = occ.addBox(0, 0, 0, e, ancho, alto)
    brazo = occ.addBox(0, 0, 0, largo, ancho, e)
    # refuerzo triangular en el centro (y = 28..32)
    p = [occ.addPoint(e, 28, e), occ.addPoint(largo - 8, 28, e), occ.addPoint(e, 28, alto - 8)]
    l = [occ.addLine(p[0], p[1]), occ.addLine(p[1], p[2]), occ.addLine(p[2], p[0])]
    cara = occ.addPlaneSurface([occ.addCurveLoop(l)])
    refuerzo = occ.extrude([(2, cara)], 0, 4, 0)[1][1]
    pieza, _ = occ.fuse([(3, pared)], [(3, brazo), (3, refuerzo)])
    # taladros de 5 mm: dos en la pared (eje X), uno en el brazo (eje Z)
    t = [occ.addCylinder(-1, y, 42, e + 2, 0, 0, 2.5) for y in (12, 48)]
    t.append(occ.addCylinder(32, 12, -1, 0, 0, e + 2, 2.5))
    occ.cut(pieza, [(3, x) for x in t])
    _exportar(ruta)


def wall_hook(ruta):
    """Gancho en J de 30 mm de ancho sobre una placa de 5 x 30 x 60 mm con dos taladros. Se construye
    con el perfil en el plano XZ y se gira para imprimirlo tumbado sobre el perfil: las capas siguen el
    gancho (lo resistente a flexión). Tras el giro: placa contra la pared en x = 0, el largo de la placa
    en Y (0..60), el ancho en Z (0..30); el gancho sale en +X y la J se abre hacia +Y."""
    import math
    occ = _nuevo("wall_hook")
    placa = occ.addBox(0, 0, 0, 5, 30, 60)
    brazo = occ.addBox(5, 0, 10, 30, 30, 8)             # brazo a z = 10..18, hasta x = 35
    anillo = occ.addCylinder(35, 0, 28, 0, 30, 0, 18)
    hueco = occ.addCylinder(35, -1, 28, 0, 32, 0, 10)
    medio, _ = occ.cut([(3, anillo)], [(3, hueco)])
    corte = occ.addBox(17, -1, 28, 40, 32, 20)          # mitad superior fuera: queda la U de abajo
    corte2 = occ.addBox(17, -1, 10, 18, 32, 18)         # y el cuarto del lado de la placa
    u, _ = occ.cut(medio, [(3, corte), (3, corte2)])
    punta = occ.addBox(45, 0, 28, 8, 30, 6)             # labio de la J
    pieza, _ = occ.fuse([(3, placa)], [(3, brazo), (3, punta)] + u)
    t = [occ.addCylinder(-1, 15, z, 7, 0, 0, 2.25) for z in (40, 52)]
    pieza, _ = occ.cut(pieza, [(3, x) for x in t])
    occ.rotate(pieza, 0, 0, 0, 1, 0, 0, math.pi / 2)     # (x, y, z) -> (x, -z, y)
    occ.translate(pieza, 0, 60, 0)                       # Y = 60 - z, Z = y
    _exportar(ruta)


def lever_arm(ruta):
    """Palanca en voladizo de 6 mm de espesor, impresa plana: cubo de radio 14 con taladro de 8 mm en el
    origen y un brazo con el borde inferior recto (y = -10) que se estrecha de 20 a 10 mm hasta la punta en x = 130 (asimétrico a propósito, ver shelf_bracket)."""
    occ = _nuevo("lever_arm")
    e = 6.0
    cubo = occ.addCylinder(0, 0, 0, 0, 0, e, 14)
    p = [occ.addPoint(*q, 0) for q in ((0, -10), (130, -10), (130, 0), (0, 10))]
    l = [occ.addLine(p[k], p[(k + 1) % 4]) for k in range(4)]
    brazo = occ.extrude([(2, occ.addPlaneSurface([occ.addCurveLoop(l)]))], 0, 0, e)[1][1]
    pieza, _ = occ.fuse([(3, cubo)], [(3, brazo)])
    occ.cut(pieza, [(3, occ.addCylinder(0, 0, -1, 0, 0, e + 2, 4))])
    _exportar(ruta)


PIEZAS = {
    # nombre: (constructor, laminador, ajustes)
    "shelf_bracket": (shelf_bracket, "orca", {"sparse_infill_density": "15%", "sparse_infill_pattern": "grid",
                                               "wall_loops": "2"}),
    "wall_hook": (wall_hook, "cura", {"relleno": 25, "patron": "gyroid", "perimetros": 3}),
    "lever_arm": (lever_arm, "cura", {"relleno": 20, "patron": "grid", "perimetros": 3}),
}


def _orca(stl, gcode, ajustes):
    sys.path.insert(0, os.path.join(os.path.dirname(AQUI), "verification"))
    from test_reader import orca
    with tempfile.TemporaryDirectory() as t:
        g = orca(stl, t, **ajustes)
        if g is None:
            raise SystemExit("OrcaSlicer not found (set LAMINAX_ORCASLICER)")
        shutil.copy(g, gcode)


def _cura(stl, gcode, ajustes):
    from slice_part import CURA, laminar
    if not CURA:
        raise SystemExit("CuraEngine not found (set LAMINAX_CURAENGINE)")
    laminar(stl, gcode, **ajustes)


def _limpiar_cabecera(gcode):
    """El G-code no debe llevar rutas ni nombres del ordenador donde se generó."""
    with open(gcode, errors="ignore") as f:
        texto = f.read()
    casa = os.path.expanduser("~")
    if casa in texto:
        texto = texto.replace(casa, "~")
    with open(gcode, "w") as f:
        f.write(texto)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--stl-only", action="store_true")
    ap.add_argument("parts", nargs="*", default=list(PIEZAS))
    a = ap.parse_args()
    for nombre in a.parts:
        construir, laminador, ajustes = PIEZAS[nombre]
        d = os.path.join(AQUI, nombre)
        os.makedirs(d, exist_ok=True)
        stl, gcode = os.path.join(d, nombre + ".stl"), os.path.join(d, nombre + ".gcode")
        construir(stl)
        print(f"✓ {nombre}.stl")
        if a.stl_only:
            continue
        (_orca if laminador == "orca" else _cura)(stl, gcode, ajustes)
        _limpiar_cabecera(gcode)
        print(f"✓ {nombre}.gcode ({laminador}, {os.path.getsize(gcode) / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
