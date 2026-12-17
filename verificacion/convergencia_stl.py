"""
Estudio de convergencia para el pipeline STL (geometría conforme + material G-code).
Varía el nivel de refinamiento uniforme de la malla tetraédrica (cada tet -> 8) y
reporta cómo convergen desplazamiento y Tsai-Wu. Es el test que decide si la nueva
arquitectura arregla la no-convergencia que tenía el pipeline de vóxeles.

Uso:
  python verificacion/convergencia_stl.py [config_stl.json] [niveles...]
"""
import os
import sys
import json
import time
import subprocess

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
import rutas  # noqa: E402
PY = sys.executable
MAT = os.path.join(RAIZ, "MATERIALES", "pla_generico.json")


def correr(config_base, n_ref):
    cfg = json.load(open(config_base))
    cfg.setdefault("malla_stl", {})["n_refinamientos"] = n_ref
    rep = os.path.join(rutas.RESULTADOS, f"_stl_{n_ref}.json")
    cfg["archivos"]["output_report"] = rep
    cfg["archivos"]["output_xdmf"] = os.path.join(rutas.RESULTADOS, f"_stl_{n_ref}.xdmf")

    cfg_oficial = os.path.join(RAIZ, "config.json")
    respaldo = cfg_oficial + ".bak_stl"
    os.rename(cfg_oficial, respaldo)
    json.dump(cfg, open(cfg_oficial, "w"))
    try:
        t0 = time.perf_counter()
        subprocess.run([PY, "prepara_pieza.py"], cwd=RAIZ, capture_output=True, check=True)
        r = subprocess.run([PY, "resuelve.py", "--config", cfg_oficial, "--mat", MAT],
                           cwd=RAIZ, capture_output=True, check=True, text=True)
        dt = time.perf_counter() - t0
    finally:
        os.remove(cfg_oficial)
        os.rename(respaldo, cfg_oficial)

    # nº de tets de la línea de log
    ntets = "?"
    for ln in r.stdout.splitlines():
        if "elementos 3D" in ln:
            ntets = ln.split(":")[1].split("elementos")[0].strip()
    rr = json.load(open(rep))["resultados"]
    return {"n": n_ref, "ntets": ntets, "despl": rr["desplazamiento_total_max_mm"],
            "tw": rr["indice_tsai_wu_maximo"],
            "tw99": rr.get("indice_tsai_wu_estructural_p99", float("nan")),
            "vm": rr["tension_von_mises_max_MPa"], "t": dt}


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else os.path.join(RAIZ, "config.json")
    niveles = [int(x) for x in sys.argv[2:]] if len(sys.argv) > 2 else [0, 1, 2, 3, 4]
    print("\n" + "=" * 74)
    print("CONVERGENCIA — PIPELINE STL (geometría conforme + material G-code)")
    print("=" * 74)
    print(f"  {'n_ref':<7}{'tets':<9}{'despl(mm)':<12}{'Δdespl':<10}{'TW_max':<10}{'TW_p99':<10}{'t(s)'}")
    print("  " + "-" * 64)
    prev = None
    for n in niveles:
        r = correr(base, n)
        d = r["despl"]
        delta = "" if prev is None else f"{(d - prev) / prev * 100:+.1f}%"
        print(f"  {n:<7}{str(r['ntets']):<9}{d:<12.4f}{delta:<10}{r['tw']:<10.2f}{r['tw99']:<10.3f}{r['t']:.1f}")
        prev = d
    print("  " + "-" * 64)
    print("  TW_max = pico crudo (inestable en interfaces). TW_p99 = robusto (debe ESTABILIZARSE).")


if __name__ == "__main__":
    main()
