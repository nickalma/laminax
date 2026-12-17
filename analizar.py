"""
analizar.py  —  Análisis LAMINAX completo en UN comando
=======================================================
Encadena todo el análisis de una pieza:

    prepara_pieza  ->  resuelve  ->  (convergencia, opcional)  ->  informe

Uso:
    python analizar.py --config config.json --mat MATERIALES/pla.json
    python analizar.py --config config_viga_impresa.json --mat MATERIALES/pla.json --convergencia

Opciones:
    --convergencia        añade el estudio de convergencia de malla al informe
    --objetivos a b c     (con --convergencia) tamaños de elemento objetivo en mm
    --reusar-malla        si este caso ya está mallado (misma huella), se salta la preparación
    --comprobar-malla     repite el caso con aristas ×1.5 y guarda cuánto cambia el resultado

Se detiene en el primer paso que falle. Funciona desde cualquier carpeta
(se sitúa solo en la carpeta del motor).
"""
import os
import sys
import json
import time
import argparse
import subprocess

PY = sys.executable
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import rutas  # noqa: E402  (carpeta de trabajo y caché JIT, heredadas por los subprocesos)


def paso(titulo, cmd):
    print("\n" + "=" * 72)
    print(f"▶  {titulo}")
    print("=" * 72)
    t = time.perf_counter()
    r = subprocess.run([PY] + cmd, cwd=AQUI)
    if r.returncode != 0:
        print(f"\n❌ Falló: {titulo} (código {r.returncode}). Se detiene el análisis.")
        sys.exit(r.returncode)
    print(f"   ✓ completado ({time.perf_counter() - t:.1f} s)")


def _malla_lista(config_rel):
    from cache_caso import ruta
    with open(os.path.join(AQUI, config_rel)) as f:
        c = json.load(f)
    return all(os.path.exists(ruta(c, n)) for n in ("funciones_datos.npz", "geometria_laminada.xdmf"))


def comprobar_malla(config_rel, mat):
    """Mismo caso con aristas ×1.5 (como galeria.py). Deja convergencia_malla.json junto al reporte."""
    import tempfile
    with open(os.path.join(AQUI, config_rel)) as f:
        c = json.load(f)
    with open(os.path.join(AQUI, c["archivos"]["output_report"])) as f:
        fino = json.load(f)
    # h es el tamaño medio; en superficie la arista es ~1.6·h con la gradación de tetgen
    c["malla"]["objetivo_malla_mm"] = round(1.5 * 1.6 * fino["modelo"]["tamano_elemento_mm"], 2)
    salida = os.path.join(AQUI, os.path.dirname(c["archivos"]["output_report"]), "convergencia_malla.json")
    with tempfile.TemporaryDirectory(dir=rutas.TRABAJO) as tmp:
        for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
            c["archivos"][k] = os.path.join(tmp, n)
        ruta = os.path.join(tmp, "c.json")
        with open(ruta, "w") as f:
            json.dump(c, f)
        for cmd in (["prepara_pieza.py", "--config", ruta], ["resuelve.py", "--config", ruta, "--mat", mat]):
            if subprocess.run([PY] + cmd, cwd=AQUI).returncode != 0:
                print("   ⚠️  No se pudo construir la malla gruesa: sin comprobación de malla.")
                with open(salida, "w") as f:
                    json.dump({"ok": False}, f)
                return
        with open(c["archivos"]["output_report"]) as f:
            grueso = json.load(f)
    var = lambda clave: round(100 * abs(grueso["resultados"][clave] / fino["resultados"][clave] - 1), 1)
    res = {"ok": True, "tets_fina": fino["modelo"]["n_elementos"], "tets_gruesa": grueso["modelo"]["n_elementos"],
           "variacion_despl_pct": var("desplazamiento_total_max_mm"),
           "variacion_fos_pct": var("factor_seguridad_minimo")}
    with open(salida, "w") as f:
        json.dump(res, f)
    print(f"   Malla ×1.5: desplazamiento {res['variacion_despl_pct']} %, FoS {res['variacion_fos_pct']} %")


def main():
    ap = argparse.ArgumentParser(description="LAMINAX - análisis completo en un comando")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="MATERIALES/pla.json")
    ap.add_argument("--convergencia", action="store_true",
                    help="Incluir estudio de convergencia de malla")
    ap.add_argument("--objetivos", nargs="*",
                    help="(con --convergencia) tamaños de elemento objetivo en mm")
    ap.add_argument("--reusar-malla", action="store_true", dest="reusar_malla",
                    help="Saltar la preparación si la caché de este caso ya existe")
    ap.add_argument("--comprobar-malla", action="store_true", dest="comprobar_malla",
                    help="Repetir con aristas ×1.5 y guardar la variación junto al reporte")
    ap.add_argument("--sin-informe", action="store_true", dest="sin_informe",
                    help="No generar el informe PDF")
    args = ap.parse_args()

    t0 = time.perf_counter()
    print("🚀 LAMINAX — análisis completo")
    print(f"   Config:   {args.config}")
    print(f"   Material: {args.mat}")
    if args.convergencia:
        print("   + estudio de convergencia de malla")

    if args.convergencia:
        # convergencia.py ya hace prepara+resuelve internamente y restaura el caso por
        # defecto al terminar, así que deja el caché y el reporte listos para el informe.
        cmd = ["convergencia.py", "--config", args.config, "--mat", args.mat]
        if args.objetivos:
            cmd += ["--objetivos"] + list(args.objetivos)
        paso("Preparación + resolución + convergencia de malla", cmd)
    else:
        if args.reusar_malla and _malla_lista(args.config):
            print("\n▶  PASO 1/3 · Preparación: se reutiliza la malla ya generada para este caso")
        else:
            paso("PASO 1/3 · Preparación (malla del STL + material del G-code)",
                 ["prepara_pieza.py", "--config", args.config])
        paso("PASO 2/3 · Resolución (FEM verificado + reporte de fallo)",
             ["resuelve.py", "--config", args.config, "--mat", args.mat])
        if args.comprobar_malla:
            print("\n" + "=" * 72 + "\n▶  COMPROBANDO MALLA (aristas ×1.5)\n" + "=" * 72)
            comprobar_malla(args.config, args.mat)

    if args.sin_informe:
        print("\n▶  PASO 3/3 · Informe PDF: desactivado (results.pdf_report = false)")
    else:
        paso("PASO 3/3 · Informe PDF (render 3D + gráficas + documento)",
             ["informe.py", "--config", args.config, "--mat", args.mat])

    # CONTROL DE CALIDAD PRE-ENTREGA: el checklist corre SIEMPRE al final. No bloquea
    # (la decisión de entregar es del ingeniero), pero deja el veredicto a la vista.
    print("\n" + "=" * 72)
    print("▶  CONTROL DE CALIDAD (checklist de entrega)")
    print("=" * 72)
    subprocess.run([PY, "checklist.py", "--config", args.config], cwd=AQUI)

    # Localizar el PDF para el mensaje final
    with open(os.path.join(AQUI, args.config)) as f:
        arch = json.load(f)["archivos"]
    print("\n" + "=" * 72)
    print(f"✅ Análisis completo en {time.perf_counter() - t0:.1f} s")
    print(f"   Resultados: {os.path.dirname(os.path.join(AQUI, arch['output_report']))}")
    if not args.sin_informe:
        print(f"   Informe:    {os.path.join(AQUI, arch['output_pdf'])}")
    print("=" * 72)


if __name__ == "__main__":
    main()
