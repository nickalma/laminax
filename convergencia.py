"""
convergencia.py  —  Estudio de convergencia de malla (para el informe)
=====================================================================
Re-malla y re-resuelve la MISMA pieza a varios tamaños de elemento y tabula cómo
varía el resultado (desplazamiento, FoS, Von Mises p99). Demuestra que la solución
es independiente de la malla en el rango de validez del modelo.

Genera RESULTADOS/convergencia.json, que informe.py incorpora si existe. Al terminar
RESTAURA el estado canónico (re-corre el caso por defecto) para no dejar el caché ni
el reporte con la última malla del estudio.

Uso:  python convergencia.py --config config.json --mat MATERIALES/pla.json
      [--objetivos 5.0 3.5 2.5]   (tamaños de elemento objetivo en mm; opcional)
"""
import os
import sys
import json
import copy
import argparse
import subprocess

PY = sys.executable


def _run(cfg_path, mat, tolerar_fallo=False):
    """Corre prepara+resuelve. Con tolerar_fallo devuelve (ok, motivo) en vez de lanzar: una
    malla del barrido que no quepa en memoria NO debe tumbar el estudio entero — se salta ese
    tamaño y se sigue con los demás (un estudio con 2 mallas sigue siendo válido)."""
    for paso, cmd in (("prepara_pieza.py", [PY, "prepara_pieza.py", "--config", cfg_path]),
                      ("resuelve.py", [PY, "resuelve.py", "--config", cfg_path, "--mat", mat])):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            if r.returncode == -9 or r.returncode == 137:
                motivo = ("se quedó SIN MEMORIA (el sistema lo mató). Esta malla es demasiado "
                          "grande para esta máquina.")
            elif r.returncode < 0 or r.returncode >= 128:
                motivo = f"terminó de forma anómala (señal {abs(r.returncode)})."
            else:
                motivo = (next((l for l in (r.stdout or "").splitlines()
                                if "ERROR" in l or "❌" in l), "")
                          or (r.stderr or "")[-300:]).strip() or f"código {r.returncode}"
            if not tolerar_fallo:
                raise RuntimeError(f"{paso}: {motivo}")
            return False, f"{paso}: {motivo}"
    return True, ""


def _resultado(report_path):
    with open(report_path) as f:
        r = json.load(f)
    res, mod = r["resultados"], r.get("modelo", {})
    return {
        "n_elementos": mod.get("n_elementos", 0),
        "tamano_mm": mod.get("tamano_elemento_mm", 0.0),
        "desplazamiento_mm": res.get("desplazamiento_total_max_mm", 0.0),
        "fos": res.get("factor_seguridad_minimo", 0.0),
        "vm_p99_MPa": res.get("tension_von_mises_estructural_p99_MPa", 0.0),
    }


def main():
    ap = argparse.ArgumentParser(description="LAMINAX - Estudio de convergencia de malla")
    ap.add_argument("--config", default="config.json")
    ap.add_argument("--mat", default="MATERIALES/pla.json")
    ap.add_argument("--objetivos", nargs="*", type=float, default=None,
                    help="Tamaños de elemento objetivo (mm). Por defecto, derivados de la escala de homogeneización.")
    args = ap.parse_args()

    with open(args.config) as f:
        config = json.load(f)

    esc = float(config.get("malla_stl", {}).get("escala_homogenizacion_mm", 3.0))
    # Rango amplio (≈2× a 0.5× la escala de homogeneización) para obtener mallas
    # bien diferenciadas (grueso / trabajo / fino) y un estudio de convergencia claro.
    objetivos = args.objetivos or [round(esc * k, 2) for k in (2.0, 1.0, 0.5)]
    objetivos = sorted(set(objetivos), reverse=True)   # de grueso a fino

    # El estudio se guarda JUNTO AL REPORTE de esta pieza (informe.py lo busca ahí). Si cada
    # pieza escribe en su propia carpeta, un convergencia.json en RESULTADOS/ nunca se
    # incorporaría al informe — y peor, podría leerse el de OTRA pieza.
    out_dir = os.path.dirname(config["archivos"].get("output_report", "RESULTADOS/x")) or "RESULTADOS"
    os.makedirs(out_dir, exist_ok=True)
    tmp_cfg = os.path.join(out_dir, "_conv_config.json")
    tmp_rep = os.path.join(out_dir, "_conv_report.json")
    conv_json = os.path.join(out_dir, "convergencia.json")

    print("🔬 LAMINAX — Estudio de convergencia de malla")
    print(f"   Tamaños objetivo (mm): {objetivos}")
    serie = []
    for obj in objetivos:
        cfg = copy.deepcopy(config)
        cfg.setdefault("malla_stl", {})["objetivo_malla_mm"] = obj
        cfg["malla_stl"].pop("n_refinamientos", None)
        cfg["archivos"] = dict(cfg["archivos"])
        cfg["archivos"]["output_report"] = tmp_rep
        with open(tmp_cfg, "w") as f:
            json.dump(cfg, f)
        ok, motivo = _run(tmp_cfg, args.mat, tolerar_fallo=True)
        if not ok:
            print(f"   objetivo {obj:>5} mm -> ⚠️  OMITIDA: {motivo}")
            continue
        r = _resultado(tmp_rep)
        serie.append(r)
        print(f"   objetivo {obj:>5} mm -> {r['n_elementos']:>6} elem, h={r['tamano_mm']:.2f} mm, "
              f"despl={r['desplazamiento_mm']:.3f} mm, FoS={r['fos']:.3f}, VM_p99={r['vm_p99_MPa']:.2f}")

    if len(serie) < 2:
        print("❌ No hay al menos DOS mallas resueltas: no se puede demostrar convergencia. "
              "Usa --objetivos con tamaños MAYORES (mallas más ligeras).")
        _run(args.config, args.mat)          # deja el caso canónico restaurado igualmente
        sys.exit(1)

    # Ordenar por nº de elementos (creciente) y deduplicar mallas idénticas
    serie.sort(key=lambda r: r["n_elementos"])
    unicos = []
    for r in serie:
        if not unicos or r["n_elementos"] != unicos[-1]["n_elementos"]:
            unicos.append(r)

    # Cambio relativo del desplazamiento respecto a la malla más fina (referencia)
    ref = unicos[-1]["desplazamiento_mm"] if unicos else 0.0
    for r in unicos:
        r["error_vs_fina_pct"] = round(100.0 * abs(r["desplazamiento_mm"] - ref) / max(ref, 1e-9), 2)

    salida = {"pieza": os.path.basename(config["archivos"]["input_stl"]),
              "serie": unicos, "referencia_desplazamiento_mm": round(ref, 4)}
    with open(conv_json, "w") as f:
        json.dump(salida, f, indent=2, ensure_ascii=False)
    print(f"   -> Guardado {conv_json} ({len(unicos)} mallas)")

    # Restaurar estado canónico (caché + reporte con la malla por defecto)
    print("   Restaurando el caso por defecto...")
    _run(args.config, args.mat)
    for f in (tmp_cfg, tmp_rep):
        if os.path.exists(f):
            os.remove(f)
    print("✅ Convergencia completada y estado canónico restaurado.")


if __name__ == "__main__":
    main()
