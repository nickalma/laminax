"""
optimize.py  —  Optimización de relleno (la pieza más ligera que cumple el FoS)
================================================================================
Dado un STL + un caso de carga + un Factor de Seguridad OBJETIVO, barre la DENSIDAD
DE RELLENO y encuentra la configuración más ligera (menos material/tiempo/coste) que
sigue cumpliendo el requisito de carga.

CÓMO (sin re-laminar): se malla y se muestrea el material UNA vez; luego se re-resuelve
para varias densidades escalando el campo de relleno en memoria (LAMINAX_INFILL_SCALE,
que solve.py aplica antes de la homogeneización Gibson-Ashby). El shell (paredes+piel)
NO cambia; solo el relleno. La masa se recalcula separando shell (fijo) + relleno (escala).

El FoS se evalúa con la tensión en el material, así que la resistencia del relleno baja con su
densidad igual que la rigidez. Es conservador: el entramado suele aguantar algo más hasta romper.

Uso (el engine_config.json lo escribe laminax.py run en la carpeta de resultados):
  python optimize.py --config .work/projects/<nombre>/engine_config.json --mat materials/pla.json
  python optimize.py --config ... --mat ... --fos 2.0 --scales 0.2 0.4 0.6 0.8 1.0
"""
import os
import sys
import json
import copy
import argparse
import subprocess

import numpy as np

from case_cache import ruta as ruta_cache

PY = sys.executable
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import paths  # noqa: E402


def _run(cmd, env_extra=None, tolerar_fallo=False):
    """Ejecuta un paso del pipeline. Si tolerar_fallo, devuelve True/False en vez de
    lanzar (un punto del barrido que no converja NO debe tumbar toda la optimización)."""
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    r = subprocess.run([PY] + cmd, cwd=AQUI, capture_output=True, text=True, env=env)
    if r.returncode != 0 and not tolerar_fallo:
        raise RuntimeError(f"Failed: {' '.join(cmd)}:\n{(r.stderr or r.stdout)[-600:]}")
    return r.returncode == 0


def _volumenes_por_tipo(gcode_file):
    """Volumen depositado (mm³) separado en shell (paredes+piel) e infill, leyendo el
    G-code con el MISMO parser del motor. Permite recalcular la masa para cualquier
    densidad hipotética: masa(λ) = (V_shell + λ·V_infill)·densidad."""
    from gcode import read_gcode_path_dense
    pts = read_gcode_path_dense(gcode_file)
    if pts is None or len(pts) == 0:
        return 0.0, 0.0
    tipos, vol = pts[:, 3], pts[:, 4]
    v_shell = float(vol[(tipos == 1) | (tipos == 2)].sum())   # paredes + piel
    v_infill = float(vol[tipos == 3].sum())
    return v_shell, v_infill


def _densidad_impresa(cache):
    """Densidad de relleno TAL COMO SE IMPRIMIÓ (para etiquetar el eje en % absoluto)."""
    try:
        rho = float(np.load(cache)["rho_relleno"])
        return rho if np.isfinite(rho) else None
    except Exception:
        return None


def _resultado(report_path):
    with open(report_path) as f:
        r = json.load(f)
    res = r.get("resultados", {})
    return {
        "fos": res.get("factor_seguridad_minimo", 0.0),
        "fos_saturado": bool(res.get("factor_seguridad_saturado", False)),
        "vm_p99_MPa": res.get("tension_von_mises_estructural_p99_MPa", 0.0),
        "desplazamiento_mm": res.get("desplazamiento_total_max_mm", 0.0),
        "dens_critico": res.get("densidad_material_punto_critico", None),
    }


def main():
    ap = argparse.ArgumentParser(description="LAMINAX — infill optimisation: the lightest infill that meets a target FoS")
    ap.add_argument("--config", default="config.json",
                    help="engine_config.json written by laminax.py run in the results folder")
    ap.add_argument("--mat", default="materials/pla.json")
    ap.add_argument("--fos", type=float, default=None,
                    help="Target FoS (default: the one in the config, or 1.5)")
    ap.add_argument("--scales", nargs="*", type=float, default=None, dest="escalas", metavar="SCALE",
                    help="Infill density factors to sweep (relative to the printed one)")
    ap.add_argument("--sweep-level", type=int, default=3, dest="nivel_barrido", metavar="LEVEL",
                    help="Internal mesh level (1-6) for the sweep: coarse = fast and robust "
                         "(it compares a TREND; confirm the optimum on a fine mesh afterwards)")
    ap.add_argument("--recommended-infill-pct", type=float, default=10.0,
                    dest="suelo_pct", metavar="PCT",
                    help="Lowest PRINTABLE infill, in absolute %% (default 10). The structural "
                         "'minimum' may be below it, but the 'recommended' one never is: very low "
                         "densities print unreliably and depend a lot on the pattern (Grid needs "
                         "~15%%, Gyroid/Crosshatch hold at ~7-8%%). Set it for the part's pattern.")
    args = ap.parse_args()

    with open(os.path.join(AQUI, args.config)) as f:
        config = json.load(f)

    fos_obj = args.fos if args.fos is not None else float(
        config.get("informe", {}).get("fos_objetivo", 1.5))
    escalas = sorted(args.escalas or [0.2, 0.35, 0.5, 0.65, 0.8, 1.0, 1.3])
    densidad = float(config.get("fabricacion", {}).get("densidad_g_cm3", 1.24))
    gcode = config["archivos"]["input_gcode"]

    print("🎯 LAMINAX — infill optimisation")
    print(f"   Target FoS: {fos_obj:g}   |   densities (× printed): {escalas}")

    # Config del BARRIDO: malla más gruesa (comparación de tendencia, rápida y robusta;
    # así el solver directo cabe bajo el límite de DOF si el iterativo diverge a baja
    # densidad). El óptimo se confirma después a la malla fina canónica.
    tmp_cfg = os.path.join(paths.RESULTADOS, "_opt_config.json")
    tmp_rep = os.path.join(paths.RESULTADOS, "_opt_report.json")
    os.makedirs(os.path.join(paths.RESULTADOS), exist_ok=True)
    cfg = copy.deepcopy(config)
    cfg["archivos"] = dict(cfg["archivos"]); cfg["archivos"]["output_report"] = tmp_rep
    cfg.setdefault("malla", {})
    cfg["malla"]["nivel_malla"] = int(max(1, min(6, args.nivel_barrido)))
    cfg["malla"].pop("objetivo_malla_mm", None)     # que mande el nivel (grueso)
    with open(os.path.join(AQUI, tmp_cfg), "w") as f:
        json.dump(cfg, f)

    # 1) Malla + material UNA vez (el barrido reutiliza este caché) -----------------
    print(f"   Preparing the part once (mesh level {cfg['malla']['nivel_malla']} + material)...")
    _run(["prepare_part.py", "--config", tmp_cfg])

    v_shell, v_infill = _volumenes_por_tipo(gcode)
    d0 = _densidad_impresa(ruta_cache(cfg, "funciones_datos.npz"))
    masa = lambda lam: (v_shell + lam * v_infill) * densidad / 1000.0   # g

    # Suelo imprimible: nos aseguramos de evaluar EXACTAMENTE la densidad recomendada
    # mínima (p.ej. 10% absoluto) para poder recomendar una config imprimible de verdad.
    suelo_pct = float(args.suelo_pct) if args.suelo_pct and args.suelo_pct > 0 else None
    if suelo_pct and d0:
        suelo_escala = (suelo_pct / 100.0) / d0
        if not any(abs(e - suelo_escala) < 1e-3 for e in escalas):
            escalas = sorted(escalas + [round(suelo_escala, 4)])
            print(f"   (printable floor {suelo_pct:g}% ≈ ×{suelo_escala:.2f} added to the sweep)")

    # 2) Barrido: re-resolver escalando la densidad de relleno ----------------------
    serie = []
    print(f"   {'×printed':>9} {'infill≈':>8} {'mass(g)':>8} {'FoS':>8} {'meets':>7}")
    for lam in escalas:
        # A baja densidad el contraste de rigidez dispara el iterativo; la malla del barrido
        # es GRUESA, así que dejamos que el solver directo (LU) actúe sin el tope de DOF
        # (aguanta el alto contraste y aquí es barato). Así los puntos ligeros SÍ se evalúan.
        ok = _run(["solve.py", "--config", tmp_cfg, "--mat", args.mat],
                  env_extra={"LAMINAX_INFILL_SCALE": str(lam),
                             "LAMINAX_LU_DOF_LIMIT": "100000000"}, tolerar_fallo=True)
        m = masa(lam)
        dens_abs = f"{100*d0*lam:.0f}%" if d0 else "—"
        if not ok:
            serie.append({"escala": lam, "densidad_infill_aprox_pct": (round(100*d0*lam, 1) if d0 else None),
                          "masa_g": round(m, 2), "fos": None, "fos_saturado": False,
                          "cumple": False, "vm_p99_MPa": None, "desplazamiento_mm": None,
                          "nota": "the solver did not converge at this density"})
            print(f"   {lam:>9.2f} {dens_abs:>8} {m:>8.1f} {'n/conv':>8} {'—':>7}")
            continue
        r = _resultado(os.path.join(AQUI, tmp_rep))
        cumple = r["fos"] >= fos_obj
        fos_txt = "≥15" if r["fos_saturado"] else f"{r['fos']:.2f}"
        serie.append({"escala": lam, "densidad_infill_aprox_pct": (round(100*d0*lam, 1) if d0 else None),
                      "masa_g": round(m, 2), "fos": round(r["fos"], 3),
                      "fos_saturado": r["fos_saturado"], "cumple": cumple,
                      "vm_p99_MPa": r["vm_p99_MPa"], "desplazamiento_mm": r["desplazamiento_mm"]})
        print(f"   {lam:>9.2f} {dens_abs:>8} {m:>8.1f} {fos_txt:>8} {'yes' if cumple else 'no':>7}")

    serie_ok = [s for s in serie if s["fos"] is not None]

    # 3) Dos lecturas del barrido ---------------------------------------------------
    #    · MÍNIMO      = lo más ligero que cumple el FoS (tope estructural; puede NO ser
    #                    imprimible de forma fiable si cae por debajo del suelo).
    #    · RECOMENDADO = lo más ligero que cumple el FoS Y es imprimible (densidad ≥ suelo).
    #    Si el mínimo estructural ya supera el suelo, ambos coinciden.
    cumplen = [s for s in serie_ok if s["cumple"]]
    base = next((s for s in serie_ok if abs(s["escala"] - 1.0) < 1e-9),
                (serie_ok[-1] if serie_ok else serie[-1]))   # lo impreso
    minimo = min(cumplen, key=lambda s: s["masa_g"]) if cumplen else None

    def _imprimible(s):
        d = s.get("densidad_infill_aprox_pct")
        return (suelo_pct is None) or (d is None) or (d >= suelo_pct - 1e-6)

    if cumplen and suelo_pct:
        imprimibles = [s for s in cumplen if _imprimible(s)]
        recomendado = min(imprimibles, key=lambda s: s["masa_g"]) if imprimibles else minimo
    else:
        recomendado = minimo
    coinciden = bool(minimo and recomendado and abs(minimo["escala"] - recomendado["escala"]) < 1e-9)

    def _dens(s):
        return (f"{s['densidad_infill_aprox_pct']:.0f}%" if s.get("densidad_infill_aprox_pct")
                else f"×{s['escala']:.2f}")
    def _fos(s):
        return "≥15" if s.get("fos_saturado") else f"{s['fos']:.2f}"

    print("\n" + "=" * 60)
    if recomendado:
        ahorro = 100.0 * (base["masa_g"] - recomendado["masa_g"]) / max(base["masa_g"], 1e-9)
        if not coinciden and minimo:
            print(f"   Structural minimum: infill {_dens(minimo)} (FoS {_fos(minimo)}) "
                  f"→ {minimo['masa_g']:.1f} g. Below the printable floor of {suelo_pct:g}%.")
        print(f"✅ RECOMMENDED (printable): infill density {_dens(recomendado)} "
              f"meets FoS ≥ {fos_obj:g} (FoS {_fos(recomendado)}).")
        print(f"   Mass: {recomendado['masa_g']:.1f} g vs {base['masa_g']:.1f} g printed "
              f"→ saves {ahorro:.0f}% of the material.")
        if coinciden:
            print(f"   (the structural minimum is already printable: minimum = recommended)")
    else:
        print(f"⚠️  No density in the sweep meets FoS ≥ {fos_obj:g}. The part needs MORE "
              f"infill (or a redesign): extend --scales above 1.0.")
    print("=" * 60)

    salida = {"pieza": os.path.basename(config["archivos"]["input_stl"]),
              "fos_objetivo": fos_obj, "densidad_impresa_aprox": (round(d0, 3) if d0 else None),
              "masa_impresa_g": round(base["masa_g"], 2), "serie": serie,
              "suelo_imprimible_pct": suelo_pct,
              "minimo": minimo, "recomendado": recomendado, "coinciden": coinciden,
              "optimo": recomendado,   # compat: el "óptimo" que se recomienda es el imprimible
              "nota": ("The infill strength is scaled with the same law as its stiffness: "
                       "the criterion is conservative at low density.")}
    with open(os.path.join(paths.RESULTADOS, "optimizacion.json"), "w") as f:
        json.dump(salida, f, indent=2, ensure_ascii=False)
    os.makedirs(os.path.join(paths.RESULTADOS, "render"), exist_ok=True)
    _grafica(serie, base, minimo, recomendado, fos_obj,
             os.path.join(paths.RESULTADOS, "render/optimizacion.png"))
    print(f"   -> {os.path.join(paths.RESULTADOS, 'optimizacion.json')}  +  render/optimizacion.png")

    # Informe PDF de la optimización
    try:
        _run(["optimization_report.py", "--config", args.config])
        print(f"   -> {os.path.join(paths.RESULTADOS, 'informe_optimizacion.pdf')}")
    except Exception as e:
        print(f"   (warning: the optimisation PDF was not written: {e})")

    # 4) Restaurar el caso IMPRESO a malla FINA (informe/caché coherentes con lo real) --
    print("   Restoring the printed case (its own mesh)...")
    _run(["prepare_part.py", "--config", args.config])
    _run(["solve.py", "--config", args.config, "--mat", args.mat])
    for f in (tmp_cfg, tmp_rep):
        p = os.path.join(AQUI, f)
        if os.path.exists(p):
            os.remove(p)
    print("✅ Optimisation finished.")


def _grafica(serie, base, minimo, recomendado, fos_obj, png):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        serie = [s for s in serie if s["fos"] is not None]      # solo puntos convergidos
        if len(serie) < 2:
            return
        x = [s["escala"] for s in serie]
        fos = [min(s["fos"], 15) for s in serie]
        masa = [s["masa_g"] for s in serie]
        fig, ax1 = plt.subplots(figsize=(7.2, 4.4))
        ax1.plot(x, fos, "-o", color="#0E454E", label="Safety factor")
        ax1.axhline(fos_obj, ls="--", lw=1.3, color="#C0473A", label=f"Target FoS = {fos_obj:g}")
        ax1.set_xlabel("Infill density (relative to the printed one)")
        ax1.set_ylabel("Safety factor", color="#0E454E")
        ax1.tick_params(axis="y", labelcolor="#0E454E")
        ax2 = ax1.twinx()
        ax2.plot(x, masa, "-s", color="#EA9A33", label="Mass (g)")
        ax2.set_ylabel("Mass (g)", color="#EA9A33")
        ax2.tick_params(axis="y", labelcolor="#EA9A33")
        coinciden = bool(minimo and recomendado and
                         abs(minimo["escala"] - recomendado["escala"]) < 1e-9)
        if minimo and not coinciden:
            ax1.axvline(minimo["escala"], ls=":", lw=1.2, color="#7E8990")
            ax1.annotate("minimum", (minimo["escala"], fos_obj),
                         textcoords="offset points", xytext=(6, 8), fontsize=9, color="#7E8990")
        if recomendado:
            ax1.axvline(recomendado["escala"], ls="--", lw=1.4, color="#0E454E")
            ax1.annotate("recommended", (recomendado["escala"], fos_obj),
                         textcoords="offset points", xytext=(6, 8), fontsize=9, color="#0E454E")
        ax1.set_title("Infill optimisation: material vs. safety factor")
        for s in ("top",):
            ax1.spines[s].set_visible(False); ax2.spines[s].set_visible(False)
        fig.tight_layout(); fig.savefig(png, dpi=130); plt.close(fig)
    except Exception as e:
        print(f"   (the chart could not be drawn: {e})")


if __name__ == "__main__":
    main()
