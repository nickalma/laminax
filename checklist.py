"""
checklist.py  —  Checklist de entrega (control de calidad antes de mandar el informe)
=======================================================================================
NO vuelve a resolver nada: lee los artefactos que ya generaron prepare_part.py +
solve.py (+ convergence.py si lo corriste) y comprueba, de un vistazo, que el caso
está listo para usarse. Pensado para correr SIEMPRE justo antes de
generar/mandar el report.pdf.

Qué comprueba (cada uno con su PORQUÉ, no solo el número):
  1. Alineación STL<->G-code   -> ¿el material se mapeó sobre la geometría correcta?
  2. Ambigüedad de orientación -> ¿la pieza es simétrica y el giro pudo quedar mal puesto?
  3. Calidad de malla          -> ¿hay tetraedros degenerados que falseen la tensión?
  4. Equilibrio (Newton)       -> ¿la reacción iguala la carga aplicada?
  5. Resultados finitos        -> ¿despl./FoS/VM no son NaN/inf?
  6. Método del solver         -> ¿hizo falta el solver directo (LU)? (vigilar en piezas grandes)
  7. Cargas/anclajes bien definidos -> ¿algún aviso de carga mal definida (caja sin normal)?
  8. Convergencia de malla     -> ¿hay un estudio que demuestre que el resultado no depende
                                   de la malla, y corresponde a ESTE caso?

Salida: PASA / AVISO / FALLA por punto + veredicto final. Código de salida 0 si no hay
ninguna FALLA (los AVISOS no bloquean entrega, pero hay que leerlos).

Uso:  python checklist.py --config config.json
"""
import argparse
import json
import os
import sys

OK, AVISO, FALLA = "✓ PASS", "⚠ WARN", "✗ FAIL"


class Resultado:
    def __init__(self):
        self.items = []     # (estado, texto)

    def add(self, estado, texto):
        self.items.append((estado, texto))

    def hay_fallo(self):
        return any(e == FALLA for e, _ in self.items)


def _cargar(path, obligatorio=True):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="LAMINAX - delivery checklist")
    ap.add_argument("--config", default="config.json")
    args = ap.parse_args()

    with open(args.config) as f:
        config = json.load(f)
    report_path = config["files"]["output_report"]
    stl_nombre = os.path.basename(config["files"]["input_stl"])

    reporte = _cargar(report_path)
    if reporte is None:
        print(f"✗ '{report_path}' does not exist. Run prepare_part.py + solve.py first.")
        sys.exit(1)

    # GUARDIA DE IDENTIDAD: varios config*.json comparten la misma ruta de salida
    # (RESULTADOS/results_report.json es "el caso actual"). Si trabajaste con otra
    # pieza después y no has vuelto a correr solve.py para ESTA, el reporte en disco
    # es de OTRA pieza: comprobar todo lo demás contra él sería validar (o entregar) el
    # caso equivocado sin saberlo. Cortar aquí con un mensaje claro.
    pieza_reporte = reporte.get("part")
    if pieza_reporte and pieza_reporte != stl_nombre:
        print(f"✗ '{report_path}' belongs to the case '{pieza_reporte}', NOT to '{stl_nombre}' "
              f"(this config's). Run prepare_part.py + solve.py for "
              f"--config {args.config} again.")
        sys.exit(1)
    if not pieza_reporte:
        print(f"⚠ The report does not say which part it is for (cache from an older version); "
              f"cannot check it matches '{stl_nombre}'. Run solve.py again.")

    R = Resultado()
    modelo = reporte.get("model", {})
    res = reporte.get("results", {})
    eq = reporte.get("equilibrium_check", {})
    solver = reporte.get("solver", {})
    alertas = reporte.get("alerts", [])

    # 1. Alineación STL<->G-code -------------------------------------------------
    align = modelo.get("stl_gcode_alignment", {})
    err = align.get("mean_error_mm", None)
    if err is None:
        R.add(AVISO, "Alignment: no data (cache from an older version; run prepare_part.py again).")
    elif err > 2.0:
        R.add(FALLA, f"Poor STL<->G-code alignment ({err:.2f} mm > 2 mm): is it the same part? "
                      f"Scaled or mirrored? The material may be mapped wrongly onto the geometry.")
    elif err > 1.0:
        R.add(AVISO, f"STL<->G-code alignment acceptable but not perfect ({err:.2f} mm). Check "
                      f"the load case view.")
    else:
        R.add(OK, f"Good STL<->G-code alignment ({err:.2f} mm).")

    # 2. Ambigüedad de orientación ------------------------------------------------
    if align.get("symmetry_ambiguity"):
        R.add(AVISO, "AMBIGUOUS orientation (almost symmetric part): several orientations fit the "
                      "shape equally well. CHECK that the material (infill/walls) is oriented as in "
                      "reality; if not, set geometry.rotation_z_deg.")
    else:
        R.add(OK, "Alignment orientation is unambiguous.")

    # 3. Calidad de malla ----------------------------------------------------------
    cal = modelo.get("mesh_quality", {})
    jmin, pct_mala = cal.get("min_scaled_jacobian"), cal.get("poor_tets_pct")
    if jmin is None:
        R.add(AVISO, "Mesh quality: no data (cache from an older version; run prepare_part.py again).")
    elif jmin < 0:
        R.add(FALLA, f"Mesh quality: there are INVERTED tetrahedra (min Jacobian {jmin:.2f} < 0). "
                      f"Geometry and material in that zone are not reliable.")
    elif pct_mala is not None and pct_mala > 2.0:
        R.add(FALLA, f"Poor mesh quality: {pct_mala:.1f}% poor tetrahedra (>2%). Check the STL "
                      f"(thin or sharp zones) or adjust mesh.surface_edge_mm.")
    elif pct_mala is not None and pct_mala > 0.0:
        R.add(AVISO, f"Mesh quality: {pct_mala:.1f}% poor tetrahedra (acceptable, but check whether "
                      f"they sit at the critical point).")
    else:
        R.add(OK, f"Good mesh quality (min Jacobian {jmin:.2f}, no poor tetrahedra).")

    # 4. Equilibrio (3ª ley de Newton) --------------------------------------------
    err_eq = eq.get("relative_error_pct")
    if err_eq is None:
        R.add(AVISO, "Equilibrium: no data in the report.")
    elif err_eq > 1.0 or not eq.get("equilibrium_ok", True):
        R.add(FALLA, f"Equilibrium NOT met (reaction differs {err_eq:.2f}% from the applied load, "
                      f">1%). A numerical or boundary-condition problem: do not rely on the result.")
    else:
        R.add(OK, f"Equilibrium correct (reaction = applied load, error {err_eq:.2f}%).")

    # 5. Resultados finitos ---------------------------------------------------------
    import math
    claves_num = ["max_displacement_mm", "safety_factor_min",
                  "von_mises_max_MPa", "tsai_wu_index_max"]
    no_finitos = [k for k in claves_num if k in res and not math.isfinite(res[k])]
    if no_finitos:
        R.add(FALLA, f"Results with NaN/inf: {', '.join(no_finitos)}. The analysis is not valid.")
    else:
        R.add(OK, "Results (displacement, FoS, stress) are finite and sensible.")

    # 6. Método del solver -----------------------------------------------------------
    metodo = solver.get("method", "")
    n_elem = modelo.get("n_elements", 0)
    if "Direct" in metodo or "LU" in metodo:
        if n_elem > 50000:
            R.add(AVISO, f"The iterative solver did not converge and LU (direct) was used on a large "
                          f"mesh ({n_elem:,} elements). Watch time and memory if the part grows; "
                          f"consider a coarser mesh or check why it diverged.")
        else:
            R.add(AVISO, f"The direct solver (LU) was used instead of the iterative one. Not a problem "
                          f"at this size ({n_elem:,} elements), but the iterative solver diverged: "
                          f"if it happens on larger parts, look into it.")
    else:
        R.add(OK, f"Solver: {metodo or 'iterative'} converged without needing the direct solver.")

    # 7. Cargas/anclajes bien definidos (avisos del propio solve.py) --------------
    avisos_carga = [a for a in alertas if "POORLY DEFINED LOAD" in a]
    if avisos_carga:
        for a in avisos_carga:
            R.add(FALLA, a)
    else:
        R.add(OK, "No load or support flagged as poorly defined.")

    otras_alertas = [a for a in alertas if "POORLY DEFINED LOAD" not in a]
    for a in otras_alertas:
        R.add(FALLA if a.startswith("CRITICAL") else AVISO, a)

    # 8. Convergencia de malla --------------------------------------------------------
    conv_path = os.path.join(os.path.dirname(report_path) or ".", "convergence.json")
    conv = _cargar(conv_path)
    doble = _cargar(os.path.join(os.path.dirname(report_path) or ".", "mesh_convergence.json"))
    if conv is None and doble is not None:       # mesh.check_convergence: la misma pieza con aristas ×1.5
        if not doble.get("ok"):
            R.add(AVISO, "The mesh check could not be done: the part could not be solved with a coarser mesh.")
        else:
            du, df = doble["displacement_change_pct"], doble["fos_change_pct"]
            txt = f"with edges ×1.5 the displacement changes {du:.1f}% and the safety factor {df:.1f}%"
            R.add(*((OK, f"Mesh check: {txt}.") if max(du, df) <= 12.0 else
                    (AVISO, f"The result still depends on the mesh: {txt}. Use a finer mesh.level.")))
    elif conv is None:
        R.add(AVISO, "No mesh convergence study for this part. Turn on mesh.check_convergence (or run "
                      "convergence.py --config " + args.config + ") to show the result does not "
                      "depend on the mesh.")
    elif conv.get("part") != stl_nombre:
        R.add(AVISO, f"There is a convergence.json but for ANOTHER part ('{conv.get('part')}'). "
                      f"Run convergence.py again for '{stl_nombre}'.")
    else:
        ref = conv.get("reference_displacement_mm", 0.0)
        despl_actual = res.get("max_displacement_mm", 0.0)
        if ref <= 0 or abs(ref - despl_actual) > 0.5 * max(despl_actual, 1e-9):
            R.add(AVISO, f"convergence.json is OUT OF DATE with the current report "
                          f"(ref {ref:.3f} mm vs report {despl_actual:.3f} mm). Run "
                          f"convergence.py again.")
        else:
            serie = conv.get("series", [])
            trabajo = serie[len(serie) // 2] if len(serie) >= 2 else (serie[-1] if serie else {})
            err_trab = trabajo.get("error_vs_finest_pct", 999)
            if err_trab > 12.0:
                R.add(FALLA, f"The displacement does NOT converge with the mesh (the working mesh differs "
                              f"{err_trab:.1f}% from a much finer one, >12%). The result is not "
                              f"reliable: check the load and support definitions (it may be a "
                              f"poorly defined load).")
            else:
                R.add(OK, f"Mesh convergence shown (the working mesh differs only "
                          f"{err_trab:.1f}% from a much finer one).")

    # --- Salida -----------------------------------------------------------------
    print("=" * 78)
    print(f"LAMINAX — quality checklist: {stl_nombre}")
    print("=" * 78)
    for estado, texto in R.items:
        print(f"  {estado}  {texto}")
    print("=" * 78)
    if R.hay_fallo():
        print("VERDICT: ✗ not ready — some checks FAIL and must be fixed.")
        sys.exit(1)
    elif any(e == AVISO for e, _ in R.items):
        print("VERDICT: ⚠ usable, but READ the warnings before relying on the report.")
    else:
        print("VERDICT: ✓ all checks pass. A competent engineer should still review it.")


if __name__ == "__main__":
    main()
