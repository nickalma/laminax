"""
analyze.py  —  Análisis LAMINAX completo en UN comando
=======================================================
Encadena todo el análisis de una pieza:

    prepara_pieza  ->  resuelve  ->  (convergencia, opcional)  ->  informe

Uso:
    python analyze.py --config config.json --mat materials/pla.json
    python analyze.py --config config_viga_impresa.json --mat materials/pla.json --convergence

Opciones:
    --convergence         añade el estudio de convergencia de malla al informe
    --targets a b c       (con --convergence) tamaños de elemento objetivo en mm
    --reuse-mesh          si este caso ya está mallado (misma huella), se salta la preparación
    --check-mesh          repite el caso con aristas ×1.5 y guarda cuánto cambia el resultado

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
import paths  # noqa: E402  (carpeta de trabajo y caché JIT, heredadas por los subprocesos)


def paso(titulo, cmd):
    print("\n" + "=" * 72)
    print(f"▶  {titulo}")
    print("=" * 72)
    t = time.perf_counter()
    r = subprocess.run([PY] + cmd, cwd=AQUI)
    if r.returncode != 0:
        print(f"\n✗ Failed: {titulo} (exit code {r.returncode}). The analysis stops here.")
        sys.exit(r.returncode)
    print(f"   ✓ done ({time.perf_counter() - t:.1f} s)")


def _malla_lista(config_rel):
    from case_cache import ruta
    with open(os.path.join(AQUI, config_rel)) as f:
        c = json.load(f)
    return all(os.path.exists(ruta(c, n)) for n in ("material_fields.npz", "material_mesh.xdmf"))


def comprobar_malla(config_rel, mat):
    """Mismo caso con aristas ×1.5 (como gallery.py). Deja mesh_convergence.json junto al reporte."""
    import tempfile
    with open(os.path.join(AQUI, config_rel)) as f:
        c = json.load(f)
    with open(os.path.join(AQUI, c["files"]["output_report"])) as f:
        fino = json.load(f)
    # h es el tamaño medio; en superficie la arista es ~1.6·h con la gradación de tetgen
    c["mesh"]["surface_edge_mm"] = round(1.5 * 1.6 * fino["model"]["element_size_mm"], 2)
    salida = os.path.join(AQUI, os.path.dirname(c["files"]["output_report"]), "mesh_convergence.json")
    with tempfile.TemporaryDirectory(dir=paths.TRABAJO) as tmp:
        for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
            c["files"][k] = os.path.join(tmp, n)
        ruta = os.path.join(tmp, "c.json")
        with open(ruta, "w") as f:
            json.dump(c, f)
        for cmd in (["prepare_part.py", "--config", ruta], ["solve.py", "--config", ruta, "--mat", mat]):
            if subprocess.run([PY] + cmd, cwd=AQUI).returncode != 0:
                print("   ⚠ The coarser mesh could not be built: no mesh check.")
                with open(salida, "w") as f:
                    json.dump({"ok": False}, f)
                return
        with open(c["files"]["output_report"]) as f:
            grueso = json.load(f)
    var = lambda clave: round(100 * abs(grueso["results"][clave] / fino["results"][clave] - 1), 1)
    res = {"ok": True, "tets_fine": fino["model"]["n_elements"], "tets_coarse": grueso["model"]["n_elements"],
           "displacement_change_pct": var("max_displacement_mm"),
           "fos_change_pct": var("safety_factor_min")}
    with open(salida, "w") as f:
        json.dump(res, f)
    print(f"   Mesh ×1.5: displacement changes {res['displacement_change_pct']} %, FoS {res['fos_change_pct']} %")


def main():
    ap = argparse.ArgumentParser(description="LAMINAX - full analysis of an engine configuration in one command")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="materials/pla.json")
    ap.add_argument("--convergence", action="store_true", dest="convergencia",
                    help="Include a mesh convergence study")
    ap.add_argument("--targets", nargs="*", dest="objetivos", metavar="MM",
                    help="(with --convergence) target element sizes in mm")
    ap.add_argument("--reuse-mesh", action="store_true", dest="reusar_malla",
                    help="Skip the preparation if this case is already in the cache")
    ap.add_argument("--check-mesh", action="store_true", dest="comprobar_malla",
                    help="Repeat with edges ×1.5 and store the change next to the report")
    ap.add_argument("--no-report", action="store_true", dest="sin_informe",
                    help="Do not write the PDF report")
    args = ap.parse_args()

    # Un mesh_convergence.json de una ejecución anterior no dice nada de esta
    with open(os.path.join(AQUI, args.config)) as f:
        previo = os.path.join(AQUI, os.path.dirname(json.load(f)["files"]["output_report"]), "mesh_convergence.json")
    if os.path.exists(previo):
        os.remove(previo)

    t0 = time.perf_counter()
    print("LAMINAX — full analysis")
    print(f"   Config:   {args.config}")
    print(f"   Material: {os.path.basename(args.mat)}")
    if args.convergencia:
        print("   + mesh convergence study")

    if args.convergencia:
        # convergence.py ya hace prepara+resuelve internamente y restaura el caso por
        # defecto al terminar, así que deja el caché y el reporte listos para el informe.
        cmd = ["convergence.py", "--config", args.config, "--mat", args.mat]
        if args.objetivos:
            cmd += ["--targets"] + list(args.objetivos)
        paso("Preparation + solve + mesh convergence", cmd)
    else:
        if args.reusar_malla and _malla_lista(args.config):
            print("\n▶  STEP 1/3 · Reusing the mesh already generated for this case")
        else:
            paso("STEP 1/3 · Preparation (mesh from the STL + material from the G-code)",
                 ["prepare_part.py", "--config", args.config])
        paso("STEP 2/3 · Solve (FEM + failure assessment)",
             ["solve.py", "--config", args.config, "--mat", args.mat])
        if args.comprobar_malla:
            print("\n" + "=" * 72 + "\n▶  MESH CHECK (edges ×1.5)\n" + "=" * 72)
            comprobar_malla(args.config, args.mat)

    if args.sin_informe:
        print("\n▶  STEP 3/3 · PDF report: off (results.pdf_report = false)")
    else:
        paso("STEP 3/3 · PDF report (3D renders + charts + document)",
             ["report.py", "--config", args.config, "--mat", args.mat])

    # CONTROL DE CALIDAD PRE-ENTREGA: el checklist corre SIEMPRE al final. No bloquea
    # (la decisión de entregar es del ingeniero), pero deja el veredicto a la vista.
    print("\n" + "=" * 72)
    print("▶  QUALITY CHECK (delivery checklist)")
    print("=" * 72)
    subprocess.run([PY, "checklist.py", "--config", args.config], cwd=AQUI)

    # Localizar el PDF para el mensaje final
    with open(os.path.join(AQUI, args.config)) as f:
        arch = json.load(f)["files"]
    print("\n" + "=" * 72)
    print(f"✓ Analysis finished in {time.perf_counter() - t0:.1f} s")
    print(f"   Results:  {os.path.dirname(os.path.join(AQUI, arch['output_report']))}")
    if not args.sin_informe:
        print(f"   Report:   {os.path.join(AQUI, arch['output_pdf'])}")
    print("=" * 72)


if __name__ == "__main__":
    main()
