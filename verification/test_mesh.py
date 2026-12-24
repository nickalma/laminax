"""
T16 — La malla de volumen reproduce el STL (mesher.py)
========================================================
El FoS se decide en la superficie, así que la malla tiene que ser la pieza. Una probeta ISO 527 con
los triángulos largos de un CAD hacía fallar el remallado: tetgen moría, la reparación de emergencia
recortaba material y quedaba una muesca de 0,46 mm en un borde recto. Esa muesca decidía el FoS.

  · La probeta se malla sin reparación de emergencia, con desviación < 0,05 mm y volumen a ±0,2 %.
  · El borde recto del tramo de ensayo sigue recto (±0,02 mm).
  · La medida de fidelidad detecta material que falta: frente a un STL 0,5 mm más ancho, da 0,5 mm.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.join(AQUI, "..")
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.join(MOTOR, "validation"))


def _mallar(stl, objetivo, salida):
    env = dict(os.environ, KMP_DUPLICATE_LIB_OK="TRUE")
    r = subprocess.run([sys.executable, os.path.join(MOTOR, "mesher.py"), stl, str(objetivo), salida],
                       capture_output=True, text=True, env=env)
    datos = {}
    for linea in r.stdout.splitlines():
        if linea.startswith("FIDELITY"):
            datos = {k: float(v) for k, _, v in (c.partition("=") for c in linea.split()[1:])}
    return r, datos


def test():
    print("=" * 70 + "\nT16 Volume mesh reproduces the STL\n" + "=" * 70)
    import pyvista as pv
    from literature import probeta_stl
    from mesher import fidelidad
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    with tempfile.TemporaryDirectory() as tmp:
        stl = os.path.join(tmp, "probeta.stl")
        probeta_stl(stl, "iso527")
        npz = os.path.join(tmp, "m.npz")
        r, f = _mallar(stl, 0.7, npz)
        comprobar(r.returncode == 0 and os.path.exists(npz), "the ISO 527 coupon can be meshed")
        comprobar("MeshFix" not in r.stdout, "no emergency repair (MeshFix)")
        comprobar(f.get("max_dev", 9) < 0.05, f"maximum deviation {f.get('max_dev', float('nan')):.4f} mm (< 0.05)")
        comprobar(abs(f.get("vol_rel", 0) - 1) < 0.002, f"mesh/STL volume {f.get('vol_rel', float('nan')):.5f} (±0.2 %)")
        d = np.load(npz)
        grid = pv.UnstructuredGrid({pv.CellType.TETRA: d["cells"]}, d["points"])
        piel = grid.extract_surface()
        borde = [piel.slice(normal="x", origin=(x + 0.013, 0, 0)).points[:, 1].max() for x in np.arange(42, 114, 2.0)]
        comprobar(max(abs(np.array(borde) - 15.0)) < 0.02,
                  f"straight edge of the gauge section: y = 15 ± {max(abs(np.array(borde) - 15.0)):.4f} mm (the notch was 0.46)")

        # La medida detecta material que falta: malla de una caja de 10 mm frente a un STL de 10,5
        caja = os.path.join(tmp, "caja.stl")
        pv.Box(bounds=(0, 10, 0, 10, 0, 2)).triangulate().save(caja)
        r2, _ = _mallar(caja, 1.0, os.path.join(tmp, "c.npz"))
        d2 = np.load(os.path.join(tmp, "c.npz"))
        ancha = os.path.join(tmp, "ancha.stl")
        ref = pv.Box(bounds=(0, 10, 0, 10.5, 0, 2)).triangulate().subdivide(4)
        ref.save(ancha)
        desv, vol = fidelidad(pv.UnstructuredGrid({pv.CellType.TETRA: d2["cells"]}, d2["points"]), ancha, ref.points)
        comprobar(abs(desv - 0.5) < 0.02 and abs(vol - 10 / 10.5) < 0.002,
                  f"against an STL 0.5 mm wider: deviation {desv:.3f} mm, volume {vol:.4f}")
    print(f"\n   {'✅ PASS' if ok else '❌ FAIL'}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
