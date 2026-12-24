"""
T18 — Piel impresa en puente (material._perdida_por_puentes)
============================================================
La primera capa de piel sobre relleno ralo se imprime en el aire y casi no trabaja. El lector lo
detecta en el G-code, capa a capa, mirando si cada cordón tiene material debajo. Se comprueba con
capas sintéticas (rejilla de 0,25 mm, cordón de 0,5 mm):

  · sobre una capa maciza no se pierde nada;
  · sobre un hueco ancho (media luz 5 mm) la primera capa se pierde entera y la segunda hereda la
    pérdida atenuada, a / a_r;
  · un hueco estrecho (media luz 0,5 mm) se salva sin pérdida;
  · sobre líneas de relleno finas cada 5 mm, la capa se pierde también encima de las líneas (un apoyo
    estrecho no salva al cordón), pero no encima de la pared maciza del borde;
  · un voladizo abierto pierde la primera capa lejos del apoyo, y las de encima se recuperan (no se
    arrastra la pérdida hacia arriba); si debajo hay soportes de impresión, no se pierde nada;
  · el diámetro de filamento que no se declara se deduce de lo llena que sale la piel.
"""
import os
import sys

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.join(AQUI, "..")
sys.path.insert(0, MOTOR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

DX, W = 0.25, 0.5
NX, NY = 160, 160                      # 40 x 40 mm


def _capas(*mascaras):
    """Muestras (ix, iy, capa) de una pila de capas dadas como máscaras booleanas."""
    ix, iy, capa = [], [], []
    for k, m in enumerate(mascaras):
        i, j = np.nonzero(m)
        ix.append(i), iy.append(j), capa.append(np.full(len(i), k))
    return np.concatenate(ix), np.concatenate(iy), np.concatenate(capa)


def test():
    print("=" * 70 + "\nT18 Bridged skin\n" + "=" * 70)
    from material import PUENTE_A0_MM, PUENTE_A1_MM, PUENTE_AR_MM, _perdida_por_puentes
    ley = (PUENTE_A0_MM, PUENTE_A1_MM, PUENTE_AR_MM)
    ok = True

    def comprobar(cond, texto):
        nonlocal ok
        ok &= bool(cond)
        print(f"   {'✅' if cond else '❌'} {texto}")

    def perdida(*mascaras, soporte=None):
        ix, iy, capa = _capas(*mascaras)
        p = _perdida_por_puentes(ix, iy, capa, NX, NY, DX, ley, W, soporte)
        campos = []
        for k in range(len(mascaras)):
            c = np.zeros((NX, NY), dtype=np.float32)
            m = capa == k
            c[ix[m], iy[m]] = p[m]
            campos.append(c)
        return campos

    lleno = np.ones((NX, NY), dtype=bool)
    centro = (slice(70, 90), slice(70, 90))

    # 1) Capa sobre capa maciza
    c = perdida(lleno, lleno, lleno)
    comprobar(max(x.max() for x in c) == 0.0, "nothing is lost over solid layers")

    # 2) Hueco ancho: marco macizo con un hueco de 10 mm (media luz 5 mm)
    marco = lleno.copy()
    marco[60:100, 60:100] = False
    c = perdida(lleno, marco, lleno, lleno)
    comprobar(c[2][centro].min() > 0.99, f"10 mm gap: the first layer is lost ({c[2][centro].mean():.2f})")
    esperado = 5.0 / PUENTE_AR_MM
    comprobar(abs(c[3][centro].mean() - esperado) < 0.05,
              f"the second layer inherits a / a_r = {esperado:.2f} ({c[3][centro].mean():.2f})")
    comprobar(c[2][:40].max() == 0.0, "outside the gap the skin is still good")

    # 3) Hueco estrecho: ranura de 1 mm (media luz 0,5 mm)
    ranura = lleno.copy()
    ranura[78:82, 20:140] = False
    c = perdida(lleno, ranura, lleno)
    comprobar(c[2].max() < 0.05, f"a 1 mm slot is bridged without loss ({c[2].max():.2f})")

    # 4) Relleno ralo: pared de 2 mm alrededor y líneas de 0,5 mm cada 5 mm en las dos direcciones
    relleno = np.zeros((NX, NY), dtype=bool)
    relleno[:8], relleno[-8:], relleno[:, :8], relleno[:, -8:] = True, True, True, True
    for i in range(8, NX - 8, 20):
        relleno[i:i + 2, :] = True
        relleno[:, i:i + 2] = True
    c = perdida(lleno, relleno, lleno)
    dentro = c[2][20:140, 20:140]
    comprobar(dentro.mean() > 0.95, f"infill every 5 mm: the layer is lost over the lines too "
                                     f"({dentro.mean():.2f})")
    comprobar(c[2][:5].max() == 0.0, "above the solid wall the skin is still good")

    # 5) Voladizo: columna de 20 mm y, encima, una losa que vuela 15 mm hacia un lado
    columna = np.zeros((NX, NY), dtype=bool)
    columna[20:100, 20:140] = True
    losa = np.zeros((NX, NY), dtype=bool)
    losa[20:160, 20:140] = True
    c = perdida(columna, columna, *[losa] * 7)
    vuelo = (slice(130, 158), slice(40, 120))
    comprobar(c[2][vuelo].min() > 0.99, "overhang without supports: the first layer is lost")
    comprobar(c[8][vuelo].max() < 0.06, f"six layers up the slab already works ({c[8][vuelo].max():.2f})")
    comprobar(c[2][30:90].max() == 0.0, "nothing is lost above the column")
    si, sj = np.nonzero(losa & ~columna)
    c = perdida(columna, columna, *[losa] * 3,
                soporte=(si, sj, np.full(len(si), 1)))
    comprobar(max(x.max() for x in c) == 0.0, "nothing is lost with supports underneath")

    # 6) Diámetro de filamento no declarado
    import re
    import tempfile
    import gcode
    from test_material import _gcode_bloque
    with tempfile.TemporaryDirectory() as tmp:
        ruta = os.path.join(tmp, "sin_diametro.gcode")
        _gcode_bloque(ruta, 30.0, 20.0, 4.0, 1.0, tipo_relleno="SKIN")   # piel maciza, 1,75 mm sin declararlo
        comprobar(gcode.detectar_diametro_filamento(ruta) == 1.75, "1.75 mm G-code, not declared: 1.75")
        with open(ruta) as f:
            texto = f.read()
        k = (1.75 / 2.85) ** 2                                # la misma pieza con filamento de 2,85 mm
        ruta2 = os.path.join(tmp, "sin_diametro_285.gcode")
        with open(ruta2, "w") as f:
            f.write(re.sub(r"(?m)^(G[0123] [^;\n]*?E)(-?[0-9.]+)",
                           lambda m: f"{m.group(1)}{float(m.group(2)) * k:.5f}", texto))
        comprobar(gcode.detectar_diametro_filamento(ruta2) == 2.85, "2.85 mm G-code, not declared: 2.85")

    print(f"\n   {'✅ PASS' if ok else '❌ FAIL'}")
    return ok


if __name__ == "__main__":
    sys.exit(0 if test() else 1)
