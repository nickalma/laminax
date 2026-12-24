"""
calibrate.py  —  Ensayos de tracción → material calibrado + validación
======================================================================
QUÉ SE MIDE Y QUÉ NO

  · MÓDULOS (E, G, ν): no se miden. Vienen de la literatura; la rigidez transfiere bien entre
    impresoras (validado a ±8 % frente a dos laboratorios) y un banco casero mide el desplazamiento
    con el travesaño, que incluye la flexibilidad de la máquina.
  · LEYES DE RELLENO: tampoco. El motor las calcula por patrón (homogenize.py).
  · RESISTENCIAS: esto sí depende del filamento y de la impresora (frente a ensayos publicados, la
    carga de rotura con datos de literatura salió entre el 48 % y el 120 % de la medida).

CÓMO SE CALIBRAN (fase A, calibración inversa)
  Una probeta impresa no es el material: tiene paredes a lo largo, pieles a ±45° y radios de
  acuerdo. Su fuerza de rotura entre su sección NO es la resistencia del cordón. Por eso cada
  probeta se describe como un caso LAMINAX (su STL, su G-code, mordazas y carga), se simula, y se
  escala el grupo de resistencias que gobierna su rotura hasta que la predicción coincide con la
  fuerza medida:
      probetas tumbadas ("plano")  →  X_T, X_C, Y_T, Y_C, S_XY
      probetas de pie   ("z")      →  Z_T, Z_C, S_XZ, S_YZ
  El material calibrado reproduce sus probetas por construcción.

  · FASE A — probetas macizas de TU impresora: 'config' + 'fuerza_rotura_N' (+ 'grupo').
  · FASE B — [OPCIONAL, informativa] barrido de densidad con curvas F–δ; el motor no la usa.
  · FASE C — pieza de validación: rotura PREDICHA con el material calibrado frente a la MEDIDA.

USO
  python calibrate.py --template                      # crea calibration/ensayos.json de ejemplo
  python calibrate.py --tests calibration/ensayos.json  # calibra + valida
"""
import os
import sys
import csv
import json
import copy
import shutil
import argparse
import subprocess

import numpy as np

PY = sys.executable
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import paths  # noqa: E402
RAIZ = AQUI   # calibration/ cuelga del repositorio (está en .gitignore); nunca fuera de él


# ----------------------------------------------------------------------------- IO CSV
def _leer_csv_2col(ruta):
    """Lee un CSV de 2 columnas (desplazamiento_mm, fuerza_N) tolerando separador ','/';'/tab
    y coma decimal (Excel en español). Ignora cabeceras/no-numéricos. Devuelve (d, F)."""
    ruta = _resolver(ruta)
    with open(ruta, "r", encoding="utf-8-sig", newline="") as f:
        muestra = f.read(2048)
        f.seek(0)
        # Detección de separador: ';' (Excel ES) tiene prioridad, luego tab, luego ','
        sep = ";" if muestra.count(";") >= max(muestra.count("\t"), muestra.count(",")) and ";" in muestra \
              else ("\t" if "\t" in muestra else ",")
        coma_decimal = sep != "," and muestra.count(",") > muestra.count(".")
        d, F = [], []
        for fila in csv.reader(f, delimiter=sep):
            if len(fila) < 2:
                continue
            a, b = fila[0].strip(), fila[1].strip()
            if coma_decimal:
                a, b = a.replace(".", "").replace(",", "."), b.replace(".", "").replace(",", ".")
            try:
                d.append(float(a)); F.append(float(b))
            except ValueError:
                continue   # cabecera o línea vacía
    if not d:
        raise ValueError(f"no numeric pairs could be read from {ruta}")
    d = np.asarray(d, float); F = np.asarray(F, float)
    orden = np.argsort(d)
    return d[orden], F[orden]


def _resolver(ruta):
    """Resuelve rutas relativas. Prueba Motor/ primero (ahí viven materials, config y
    RESULTADOS) y luego la RAÍZ (ahí cuelga calibration). Acepta ficheros que aún no
    existen si su carpeta padre existe (p.ej. el material de salida a escribir)."""
    if os.path.isabs(ruta):
        return ruta
    for base in (AQUI, RAIZ):
        p = os.path.join(base, ruta)
        if os.path.exists(p) or os.path.isdir(os.path.dirname(p)):
            return p
    return os.path.join(AQUI, ruta)


# ------------------------------------------------------------------- AJUSTE DE UNA PROBETA
def _area_mm2(ens):
    if ens.get("area_mm2"):
        return float(ens["area_mm2"])
    return float(ens["ancho_mm"]) * float(ens["espesor_mm"])


def ajustar_probeta(ens, elastico_frac):
    """De una curva F–δ saca E (rigidez) y la resistencia. E = pendiente de σ–ε en la zona
    elástica (puntos con F ≤ elastico_frac·F_max), ajuste por mínimos cuadrados POR EL ORIGEN
    (la tara pone el cero). resistencia = F_max/A."""
    d, F = _leer_csv_2col(ens["csv"])
    A = _area_mm2(ens)
    L = float(ens["long_util_mm"])
    sigma = F / A                 # MPa  (N / mm²)
    eps = d / L                   # -
    Fmax = float(F.max())
    resistencia = Fmax / A        # MPa

    mask = F <= elastico_frac * Fmax
    if mask.sum() < 2:            # muy pocos puntos elásticos: usa la mitad inferior
        mask = eps <= np.median(eps)
    e, s = eps[mask], sigma[mask]
    denom = float(np.sum(e * e))
    E = float(np.sum(e * s) / denom) if denom > 0 else float("nan")   # σ = E·ε por el origen
    # R² del ajuste por el origen
    ss_res = float(np.sum((s - E * e) ** 2))
    ss_tot = float(np.sum(s * s))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return {"id": ens.get("id", "?"), "E_MPa": round(E, 1), "resistencia_MPa": round(resistencia, 2),
            "F_rotura_N": round(Fmax, 1), "area_mm2": round(A, 2), "R2": round(r2, 4),
            "n_puntos": int(len(d)), "n_elasticos": int(mask.sum())}


# ---------------------------------------------------------------------- LEYES DE INFILL
# ============================================================ LITERATURA → MATERIAL JSON
# Densidad del filamento (g/cm³) por familia. Se usa para peso/coste; no es estructural.
DENSIDADES_G_CM3 = {
    "PLA": 1.24, "PLA-CF": 1.29, "PETG": 1.27, "PETG-CF": 1.30, "ABS": 1.04, "ASA": 1.07,
    "TPU": 1.21, "PA": 1.14, "PA-CF": 1.19, "PC": 1.20, "PP": 0.90, "HIPS": 1.04,
}
_EJE = {"X": 0, "Y": 1, "Z": 2}
_RES_T = {"X": "X_T", "Y": "Y_T", "Z": "Z_T"}


def _num(v):
    """Float tolerante: acepta coma decimal y celdas vacías."""
    if v is None:
        return None
    s = str(v).strip().replace(" ", "")
    if not s or s.startswith("#"):
        return None
    if "," in s and "." not in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _leer_csv_dicts(ruta):
    """Lee un CSV con cabecera a lista de dicts. Tolera ';' (Excel ES) y '#' de comentario."""
    ruta = _resolver(ruta)
    if not os.path.exists(ruta):
        return []
    with open(ruta, "r", encoding="utf-8-sig", newline="") as f:
        muestra = f.read(4096); f.seek(0)
        sep = ";" if muestra.count(";") > muestra.count(",") else ","
        filas = []
        for fila in csv.DictReader(f, delimiter=sep):
            d = {(k or "").strip(): (v or "").strip() for k, v in fila.items() if k}
            if not d.get("material") or d["material"].startswith("#"):
                continue           # fila vacía o comentario
            filas.append(d)
    return filas


def _material_vacio(nombre):
    return {"nombre": nombre,
            "densidad_g_cm3": DENSIDADES_G_CM3.get(nombre.upper(), 1.24),
            "material_filamento": {"E_xyz": [None, None, None], "nu_xyz": [0.35, 0.35, 0.35],
                                   "G_xyz": [None, None, None],
                                   "alpha_xyz": [6e-5, 8e-5, 1e-4]},
            "resistencias_rotura_MPa": {},
            "_procedencia": {"metodo": "literatura", "fuentes": [], "avisos": []}}


_GRADOS_SOSPECHOSOS = ("tough", "sparkle", "hyper", "silk", "matte", "wood", "-cf", " cf",
                       "carbon", "glow", "flex", "high speed")


def _informe_coherencia(solido):
    """Lista qué fuentes cubren X, Y y Z por sí solas. Una fuente coherente (mismo montaje,
    mismo material, mismos ajustes) vale MÁS que promediar diez estudios sueltos."""
    por_fuente = {}
    for f in solido:
        fu = (f.get("fuente") or "?").strip()
        o = f.get("orientacion", "").strip().upper()
        if o in ("X", "Y", "Z"):
            d = por_fuente.setdefault(fu, {"ejes": set(), "tipo": (f.get("tipo_fuente") or "?")})
            if _num(f.get("E_MPa")) or _num(f.get("resistencia_MPa")):
                d["ejes"].add(o)
    completas = {k: v for k, v in por_fuente.items() if v["ejes"] >= {"X", "Y", "Z"}}
    print("\n   CONSISTENT SOURCES (each covers X, Y and Z on its own):")
    if completas:
        for k, v in sorted(completas.items()):
            print(f"      ★ {k}  [{v['tipo']}]")
        print("      → Most reliable: use ONE of them alone:  --only-source \"<part of its name>\"")
    else:
        print("      (none) — every source is partial; values will be averaged across studies.")
    parciales = {k: v for k, v in por_fuente.items() if k not in completas}
    if parciales:
        print("   Partial sources: " + ", ".join(f"{k}({''.join(sorted(v['ejes']))})"
                                                   for k, v in sorted(parciales.items())))
    return completas


def construir_desde_literatura(csv_solido="calibration/literatura_solido.csv",
                               csv_relleno="calibration/literatura_relleno.csv",
                               solo_fuente=None):
    """Construye un materials/<material>[-<grado>].json por cada material de los CSV.

    · literatura_solido.csv  -> E_xyz y resistencias (probetas 100% MACIZAS, por orientación).
    · literatura_relleno.csv -> no se usa: las leyes de relleno las calcula homogenize.py.

    GUARDIAS (aprendidas a base de datos reales):
      · MEDIANA, no media (un par de estudios raros no arrastran el resultado).
      · Columna `grado`: Tough/Sparkle/CF… son OTRO material, no se promedian con el estándar.
      · Columna `usar`=0 para excluir una fila a mano.
      · Guardia FÍSICA: si sale Ez >= Ex la anisotropía está invertida -> NO se escribe.
    """
    solido = _leer_csv_dicts(csv_solido)
    relleno = _leer_csv_dicts(csv_relleno)
    if not solido:
        raise SystemExit(f"❌ No data in {csv_solido}. Create the templates with "
                         f"`python calibrate.py --literature-template` and fill them in.")

    def _activa(f):
        return (f.get("usar", "").strip() or "1") not in ("0", "no", "No", "NO")
    solido = [f for f in solido if _activa(f)]
    relleno = [f for f in relleno if _activa(f)]

    _informe_coherencia(solido)
    if solo_fuente:
        n0 = len(solido)
        solido = [f for f in solido if solo_fuente.lower() in (f.get("fuente") or "").lower()]
        relleno = [f for f in relleno if solo_fuente.lower() in (f.get("fuente") or "").lower()]
        print(f"\n   🔎 --only-source «{solo_fuente}»: {len(solido)}/{n0} solid rows kept.")
        if not solido:
            raise SystemExit(f"❌ No solid row matches «{solo_fuente}».")

    # probetas con relleno NO sirven para las constantes del macizo
    for f in solido:
        r = _num(f.get("relleno_pct"))
        if r is not None and r < 99:
            print(f"   ⚠️  row of {f['material']} ({f.get('fuente','?')}) dropped: "
                  f"infill {r:g}% — solid constants need 100%.")
    solido = [f for f in solido if (_num(f.get("relleno_pct")) or 100) >= 99]

    # red de seguridad: grados modificados colados sin marcar
    for f in solido:
        if (f.get("grado", "").strip()):
            continue
        txt = ((f.get("notas") or "") + " " + (f.get("fuente") or "")).lower()
        hit = next((k for k in _GRADOS_SOSPECHOSOS if k in txt), None)
        if hit:
            print(f"   ⚠️  «{f.get('fuente','?')}» mentions '{hit.strip()}' but `grado` is empty: "
                  f"if it is a modified grade, put it in `grado` (it is ANOTHER material) or set `usar`=0.")

    def clave(f):
        g = (f.get("grado", "").strip() or "estandar")
        return (f["material"].strip().upper(), g)

    claves = sorted({clave(f) for f in solido})
    escritos = []
    print("📚 LAMINAX — material database from the literature")

    for mat, grado in claves:
        nombre = mat if grado == "estandar" else f"{mat} {grado}"
        M = _material_vacio(mat)
        M["nombre"] = nombre
        filas = [f for f in solido if clave(f) == (mat, grado)]
        fuentes, avisos = set(), []

        # --- E y resistencia por orientación: MEDIANA + informe de dispersión ----------
        print(f"\n   ── {nombre} ──")
        for o, idx in _EJE.items():
            sub = [f for f in filas if f.get("orientacion", "").strip().upper() == o]
            Es = [v for v in (_num(f.get("E_MPa")) for f in sub) if v]
            Rs = [v for v in (_num(f.get("resistencia_MPa")) for f in sub) if v]
            if Es:
                M["material_filamento"]["E_xyz"][idx] = round(float(np.median(Es)), 1)
                disp = max(Es) / min(Es)
                aviso = "  ⚠️ HIGH SCATTER: check or exclude with `usar`=0" if disp > 1.6 else ""
                print(f"      E{o.lower()}: n={len(Es)} med={np.median(Es):7.1f} "
                      f"[{min(Es):.0f}–{max(Es):.0f}] ×{disp:.2f}{aviso}")
                if disp > 1.6:
                    avisos.append(f"E{o.lower()}: scatter ×{disp:.2f} between sources.")
            if Rs:
                M["resistencias_rotura_MPa"][_RES_T[o]] = round(float(np.median(Rs)), 2)
                disp = max(Rs) / min(Rs)
                if disp > 1.6:
                    avisos.append(f"{_RES_T[o]}: scatter ×{disp:.2f} between sources.")
                print(f"      {_RES_T[o]:3s}: n={len(Rs)} med={np.median(Rs):7.2f} "
                      f"[{min(Rs):.1f}–{max(Rs):.1f}] ×{disp:.2f}"
                      + ("  ⚠️ HIGH SCATTER" if disp > 1.6 else ""))
            for f in sub:
                if f.get("fuente"):
                    fuentes.add(f["fuente"])
            nus = [v for v in (_num(f.get("nu")) for f in sub) if v]
            if nus:
                M["material_filamento"]["nu_xyz"][idx] = round(float(np.median(nus)), 3)

        E = M["material_filamento"]["E_xyz"]
        R = M["resistencias_rotura_MPa"]
        if not E[0]:
            print(f"      ❌ no E data along X -> {nombre} skipped.")
            continue
        if not E[1]:
            E[1] = E[0]; avisos.append("Ey not reported: Ex is used.")
        if not E[2]:
            E[2] = round(0.75 * E[0], 1)
            avisos.append("Ez not reported: estimated as 0.75·Ex. LOOK for standing coupons.")
        if not R.get("Y_T"):
            R["Y_T"] = R.get("X_T"); avisos.append("Y_T not reported: X_T is used.")
        if not R.get("Z_T") and R.get("X_T"):
            R["Z_T"] = round(0.55 * R["X_T"], 2)
            avisos.append("Z_T not reported: estimated as 0.55·X_T. It is THE critical number: find it.")

        # --- GUARDIA FÍSICA: el FDM es más débil ENTRE capas -------------------------
        if E[2] >= E[0]:
            print(f"      ❌ INVERTED ANISOTROPY: Ez={E[2]} >= Ex={E[0]}. Physically impossible "
                  f"in FDM.\n         Usual cause: incompatible studies mixed together. Set "
                  f"`usar`=0 on the odd ones or split them with `grado`. {nombre} NOT written.")
            continue
        if R.get("Z_T") and R.get("X_T") and R["Z_T"] > R["X_T"]:
            print(f"      ❌ Z_T={R['Z_T']} > X_T={R['X_T']}: impossible. {nombre} NOT written.")
            continue

        # --- derivados no reportados: compresión ≈1.3×tracción, cortantes, G ----------
        for o in ("X", "Y", "Z"):
            t = R.get(f"{o}_T")
            if t and not R.get(f"{o}_C"):
                R[f"{o}_C"] = round(1.3 * t, 2)
        R.setdefault("S_XY", round(0.6 * R.get("X_T", 40), 2))
        R.setdefault("S_XZ", round(0.5 * R.get("X_T", 40), 2))
        R.setdefault("S_YZ", round(0.45 * R.get("X_T", 40), 2))
        nu = M["material_filamento"]["nu_xyz"]
        M["material_filamento"]["G_xyz"] = [round(E[i] / (2 * (1 + nu[i])), 1) for i in range(3)]
        avisos.append("Compression ≈ 1.3 × tension, shears and G estimated (not measured).")

        # Las leyes de relleno no se ajustan aquí: las calcula homogenize.py por patrón. Los
        # estudios de relleno publicados ensayan probetas CON pared, y el motor ya modela la pared
        # aparte, así que meterlos contaría el shell dos veces.
        if any(clave(f) == (mat, grado) for f in relleno):
            print("      · infill rows are not used: the engine computes each pattern (homogenize.py).")

        M["_procedencia"]["fuentes"] = sorted(fuentes)
        M["_procedencia"]["avisos"] = avisos
        slug = mat.lower().replace(" ", "_")
        if grado != "estandar":
            slug += "-" + grado.lower().replace(" ", "_")
        ruta = _resolver(f"materials/{slug}.json")
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(M, f, indent=4, ensure_ascii=False)
        escritos.append(f"materials/{slug}.json")
        print(f"      ✅ {nombre}: E_xyz={E}  Z_T={R.get('Z_T')} MPa  ({len(fuentes)} sources) "
              f"-> materials/{slug}.json"
              + ("".join(f"\n         ⚠️  {a}" for a in avisos if "not reported" in a)))

    print(f"\n✅ {len(escritos)} materials written: {', '.join(escritos)}")
    return escritos


def ajustar_ley_potencia(densidades, ratios):
    """Ajusta ratio = C·densidad^n por regresión lineal en log-log. Devuelve (C, n, R²)."""
    x = np.log(np.asarray(densidades, float))
    y = np.log(np.asarray(ratios, float))
    n, lnC = np.polyfit(x, y, 1)
    yhat = n * x + lnC
    ss_res = float(np.sum((y - yhat) ** 2)); ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 1.0
    return float(np.exp(lnC)), float(n), round(r2, 4)


# --------------------------------------------------------------------------------- MAIN
def main():
    ap = argparse.ArgumentParser(description="LAMINAX — calibrate the material strengths from your own tensile tests")
    ap.add_argument("--tests", dest="ensayos", metavar="FILE", default="calibration/ensayos.json",
                    help="JSON describing the coupons (see --template)")
    ap.add_argument("--template", action="store_true", dest="plantilla",
                    help="Write an example calibration/ensayos.json and exit")
    ap.add_argument("--literature-template", action="store_true", dest="plantilla_literatura",
                    help="Create the 2 CSV files to fill with numbers from papers, and exit")
    ap.add_argument("--literature", action="store_true", dest="literatura",
                    help="Build materials/<material>.json from the literature CSV files "
                         "(solid moduli and strengths), and exit")
    ap.add_argument("--only-source", default=None, dest="solo_fuente", metavar="TEXT",
                    help="Use ONLY the rows whose `fuente` contains TEXT. Most reliable: one "
                         "consistent source that covers X/Y/Z on its own (the output lists them)")
    args = ap.parse_args()

    if args.plantilla_literatura:
        return plantilla_literatura()
    if args.literatura:
        return construir_desde_literatura(solo_fuente=args.solo_fuente)
    if args.plantilla:
        return generar_plantilla()

    ruta_ens = _resolver(args.ensayos)
    if not os.path.exists(ruta_ens):
        raise SystemExit(f"❌ {args.ensayos} does not exist. Create the template with:  python calibrate.py --template")
    with open(ruta_ens, encoding="utf-8") as f:
        plan = json.load(f)

    mat_base = plan.get("material_base", "materials/pla_generic.json")
    mat_out = plan.get("salida_material", "materials/pla_calibrado.json")
    elastico_frac = float(plan.get("elastico_frac", 0.4))
    with open(_resolver(mat_base), encoding="utf-8") as f:
        material = json.load(f)
    mat = copy.deepcopy(material)

    reporte = {"material_base": mat_base, "material_calibrado": mat_out, "probetas": [],
               "fase_A": {}, "fase_B": {}, "fase_C": []}

    ensayos = plan.get("ensayos", [])
    procesadas = {e["id"]: ajustar_probeta(e, elastico_frac)
                  for e in ensayos if e.get("fase") in ("A", "B") and e.get("csv") and e.get("long_util_mm")}
    reporte["probetas"] = list(procesadas.values())

    print("🔬 LAMINAX — material calibration")
    print(f"   Base: {mat_base}  →  output: {mat_out}")
    print(f"   {'coupon':>12} {'E(MPa)':>9} {'σfail(MPa)':>10} {'R²':>7} {'pts':>5}")
    for e in ensayos:
        r = procesadas.get(e.get("id"))
        if r:
            print(f"   {r['id']:>12} {r['E_MPa']:>9.0f} {r['resistencia_MPa']:>10.2f} "
                  f"{r['R2']:>7.3f} {r['n_elasticos']:>2}/{r['n_puntos']:<2}")

    # ---- FASE A: calibración inversa de las resistencias ---------------------------------
    faseA = [e for e in ensayos if e.get("fase") == "A"]
    sin_config = [e.get("id", "?") for e in faseA if not e.get("config")]
    if sin_config:
        raise SystemExit(
            "❌ Phase A coupons need 'config' (the LAMINAX case of the coupon as it was printed: STL, "
            f"G-code, grips and load) and 'fuerza_rotura_N'. Missing in: {sin_config}.\n"
            "   A printed coupon is not the material: it has walls, ±45° skins and fillets, and its "
            "force/area is not the bead strength. The calibration simulates the coupon and scales the "
            "strengths until LAMINAX reproduces the measured failure.")
    if faseA:
        mat = calibrar_resistencias(faseA, mat, mat_out, reporte)

    # ---- FASE B: barrido de densidad por patrón → ley de potencia -----------------------
    porpat = {}
    for e in ensayos:
        if e.get("fase") != "B":
            continue
        pat = e.get("patron", "Grid")
        fam = "z" if e["orientacion"].upper() == "Z" else "xy"
        porpat.setdefault(pat, {"xy": [], "z": []})
        porpat[pat][fam].append((float(e["densidad"]), procesadas[e["id"]]["E_MPa"]))

    for pat, fams in porpat.items():
        pab = mat.setdefault("_relleno_medido", {}).setdefault(pat, {})
        info = {}
        for fam, key_C, key_n, eidx in (("xy", "C_xy", "n_xy", 0), ("z", "C_z", "n_z", 2)):
            pts = sorted(fams[fam])
            if len(pts) < 2:
                continue
            dens = [p[0] for p in pts]; Eeff = [p[1] for p in pts]
            # E del macizo (densidad 1.0): el punto medido a 100%, o el E_xyz de fase A
            E_sol = next((E for dd, E in pts if abs(dd - 1.0) < 1e-6),
                         mat["material_filamento"]["E_xyz"][eidx])
            ratios = [E / E_sol for E in Eeff]
            C, n, r2 = ajustar_ley_potencia(dens, ratios)
            pab[key_C] = round(C, 4); pab[key_n] = round(n, 4)
            info[fam] = {"C": round(C, 4), "n": round(n, 4), "R2": r2,
                         "E_solido_MPa": round(E_sol, 1), "densidades": dens}
        if info:
            reporte["fase_B"][pat] = info
            txt = ", ".join(f"{fam}: C={v['C']}, n={v['n']} (R²={v['R2']})" for fam, v in info.items())
            print(f"   PHASE B [{pat}] → {txt}")

    # ---- Escribir material calibrado ---------------------------------------------------
    # solve.py quita el aviso de material sin calibrar solo con esta marca
    mat.setdefault("_procedencia", {})["metodo"] = "calibrado"
    mat["_procedencia"]["calibrado_con"] = args.ensayos
    ruta_out = _resolver(mat_out)
    if os.path.exists(ruta_out):
        shutil.copyfile(ruta_out, ruta_out + ".bak")
    with open(ruta_out, "w", encoding="utf-8") as f:
        json.dump(mat, f, indent=4, ensure_ascii=False)
    print(f"\n✅ Calibrated material written: {mat_out}")

    # ---- FASE C: validación con LAMINAX (opcional) -------------------------------------
    faseC = [e for e in ensayos if e.get("fase") == "C" and e.get("config")]
    for e in faseC:
        res = validar_pieza(e, mat_out)
        reporte["fase_C"].append(res)

    os.makedirs(os.path.join(paths.RESULTADOS), exist_ok=True)
    with open(os.path.join(paths.RESULTADOS, "calibracion_reporte.json"), "w", encoding="utf-8") as f:
        json.dump(reporte, f, indent=2, ensure_ascii=False)
    print(f"   -> {os.path.join(paths.RESULTADOS, 'calibracion_reporte.json')}")


# Resistencias que escala cada grupo de probetas. "plano": probeta tumbada (la carga va por los
# cordones y entre cordones de una misma capa). "z": probeta de pie (la carga cruza las capas).
GRUPOS_RESISTENCIA = {
    "plano": ("X_T", "X_C", "Y_T", "Y_C", "S_XY"),
    "z": ("Z_T", "Z_C", "S_XZ", "S_YZ"),
}


def _analizar(cfg, material):
    """Corre LAMINAX sobre un config. Devuelve (reporte, F aplicada) o (None, None) si falla."""
    ok = subprocess.run([PY, "analyze.py", "--config", cfg, "--mat", material],
                        cwd=AQUI, capture_output=True, text=True, env=dict(os.environ))
    if ok.returncode != 0:
        print(f"   ⚠️  the analysis of {cfg} failed:\n{(ok.stderr or ok.stdout)[-400:]}")
        return None, None
    with open(_resolver(cfg), encoding="utf-8") as f:
        salida = json.load(f)["archivos"]["output_report"]
    with open(os.path.join(AQUI, salida), encoding="utf-8") as f:
        return json.load(f), _carga_config(cfg)


def _rotura_predicha(rep, F_apl):
    """Carga de rotura = la de la envolvente (pared y piel). El primer daño del relleno se informa
    aparte: un ensayo mide la carga máxima, no cuándo cruje el relleno."""
    res = rep["resultados"]
    fos = float(res.get("factor_seguridad_paredes_pieles", res.get("factor_seguridad_minimo", 0.0)))
    return fos * F_apl, fos, bool(res.get("factor_seguridad_saturado", False))


def calibrar_resistencias(faseA, mat, mat_out, reporte, max_iter=3, tol=0.01):
    """Calibración inversa. Para cada grupo de probetas (tumbadas, de pie) busca el factor k que,
    aplicado a las resistencias del grupo, hace que LAMINAX prediga la rotura medida en SU probeta,
    con su G-code. Así el material calibrado reproduce las probetas por construcción y la pieza de
    validación (fase C) es una predicción de verdad.

    Antes se asignaba fuerza/área de la probeta a X_T. Con una probeta ISO 527 maciza LAMINAX predecía
    después un 13 % menos de lo que se acababa de medir en ella: el fallo empieza en el radio de
    acuerdo y la sección mezcla paredes a 0° con pieles a ±45°. Los módulos no se tocan: la rigidez
    medida con el travesaño de un banco casero incluye la flexibilidad de la máquina."""
    grupos = {}
    for e in faseA:
        g = str(e.get("grupo") or ("z" if str(e.get("orientacion", "")).upper() == "Z" else "plano")).lower()
        if g not in GRUPOS_RESISTENCIA:
            raise SystemExit(f"❌ Coupon {e.get('id')}: unknown group '{g}' (use 'plano' for flat or 'z' for standing).")
        grupos.setdefault(g, []).append(e)
    tmp = _resolver(mat_out) + ".tmp.json"
    print("\n   PHASE A — inverse calibration (simulate each coupon and scale until its failure is reproduced)")
    for it in range(max_iter):
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(mat, f, indent=4, ensure_ascii=False)
        peor = 0.0
        for g, probetas in grupos.items():
            ks, filas = [], []
            for e in probetas:
                rep, F_apl = _analizar(e["config"], os.path.relpath(tmp, AQUI))
                if rep is None:
                    continue
                F_pred, fos, sat = _rotura_predicha(rep, F_apl)
                if sat or F_pred <= 0:
                    print(f"   ⚠️  {e.get('id')}: FoS saturated; raise the load in the coupon config.")
                    continue
                F_med = float(e["fuerza_rotura_N"])
                ks.append(F_med / F_pred)
                filas.append({"id": e.get("id"), "F_medida_N": F_med, "F_predicha_N": round(F_pred, 1)})
            if not ks:
                continue
            k = float(np.mean(ks))
            cv = float(np.std(ks) / k) if len(ks) > 1 else None
            R = mat["resistencias_rotura_MPa"]
            for clave in GRUPOS_RESISTENCIA[g]:
                R[clave] = round(R[clave] * k, 2)
            peor = max(peor, abs(k - 1.0))
            reporte["fase_A"].setdefault(g, []).append({"iteracion": it + 1, "factor": round(k, 4),
                                                        "dispersion_cv": None if cv is None else round(cv, 3),
                                                        "probetas": filas})
            print(f"   [{g}] iteration {it + 1}: factor {k:.3f}"
                  + (f" (scatter between coupons {100 * cv:.0f} %)" if cv is not None else "")
                  + " → " + ", ".join(f"{c}={R[c]}" for c in GRUPOS_RESISTENCIA[g][:3]) + "…")
        if peor < tol:
            break
    if os.path.exists(tmp):
        os.remove(tmp)
    return mat


def validar_pieza(ens, mat_out):
    """FASE C: corre el pipeline con el material calibrado sobre la pieza de validación y
    compara la carga de rotura PREDICHA (F_aplicada × FoS, escala lineal) con la MEDIDA."""
    cfg = ens["config"]; F_med = float(ens["fuerza_rotura_N"])
    print(f"\n   PHASE C — validating '{ens.get('id','?')}' with {cfg} …")
    rep, F_apl = _analizar(cfg, mat_out)
    if rep is None:
        return {"id": ens.get("id"), "error": "analysis failed"}
    F_pred, fos, sat = _rotura_predicha(rep, F_apl)
    F_dano = rep["resultados"].get("carga_primer_dano_relleno_N")
    err = 100.0 * (F_pred - F_med) / F_med
    marca = "✅" if abs(err) <= 15 else "⚠️"
    print(f"   {marca} measured failure {F_med:.0f} N  vs  predicted {F_pred:.0f} N "
          f"(walls & skin FoS {'≥15' if sat else f'{fos:.2f}'} × {F_apl:.0f} N)  →  error {err:+.0f}%"
          + ("  [FoS saturated: lower bound]" if sat else "")
          + (f"\n      first infill damage predicted at {F_dano:.0f} N" if F_dano else ""))
    return {"id": ens.get("id"), "config": cfg, "F_rotura_medida_N": F_med,
            "F_aplicada_N": F_apl, "fos_paredes_pieles": fos, "fos_saturado": sat,
            "F_rotura_predicha_N": round(F_pred, 1), "F_primer_dano_relleno_N": F_dano,
            "error_pct": round(err, 1)}


def _carga_config(cfg):
    """Magnitud de la fuerza aplicada en el config (norma del primer vector_N)."""
    try:
        with open(_resolver(cfg), encoding="utf-8") as f:
            c = json.load(f)
        for fz in c.get("condiciones_contorno", {}).get("fuerzas", []):
            v = fz.get("vector_N")
            if v:
                return float(np.linalg.norm(v))
    except Exception:
        pass
    return None


# ------------------------------------------------------- PLANTILLAS CSV DE LITERATURA
COLS_SOLIDO = ["material", "grado", "marca", "orientacion", "E_MPa", "resistencia_MPa", "nu",
               "relleno_pct", "altura_capa_mm", "temp_boquilla_C", "velocidad_mm_s",
               "norma_probeta", "tipo_fuente", "fuente", "doi_url", "usar", "notas"]
COLS_RELLENO = ["material", "grado", "marca", "patron", "orientacion", "densidad_pct", "E_MPa",
                "resistencia_MPa", "altura_capa_mm", "temp_boquilla_C", "velocidad_mm_s",
                "tipo_fuente", "fuente", "doi_url", "usar", "notas"]


def plantilla_literatura():
    """Crea los dos CSV donde volcar los números leídos de papers (uno por fila)."""
    cal = os.path.join(RAIZ, "calibration")
    os.makedirs(cal, exist_ok=True)

    s = os.path.join(cal, "literatura_solido.csv")
    with open(s, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS_SOLIDO)
        w.writerow(["# 100% SOLID COUPONS. orientacion: X=flat with beads PARALLEL to the load "
                    "(raster 0), Y=flat with beads PERPENDICULAR (raster 90), Z=STANDING/vertical "
                    "(the critical one). grado: empty=standard; Tough/Sparkle/CF/Silk... are ANOTHER "
                    "material and go with their grade. tipo_fuente: paper|thesis|TDS. usar=0 excludes "
                    "the row. Leave empty what the paper does not say."] + [""] * 16)
        w.writerow(["PLA", "", "Example Brand", "X", "3350", "52", "0.35", "100", "0.2", "210", "50",
                    "ASTM D638", "paper", "Author et al. 2021, J. Mater.", "10.xxxx/xxxx", "1",
                    "example: delete this row"])
    r = os.path.join(cal, "literatura_relleno.csv")
    with open(r, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(COLS_RELLENO)
        w.writerow(["# Studies that VARY the infill %. orientacion: XY=flat, Z=standing. "
                    "Include the densidad_pct=100 row (solid reference). At least 3 densities of the "
                    "SAME study and pattern are needed. These rows are informative: the engine computes "
                    "each pattern itself."] + [""] * 15)
        w.writerow(["PLA", "", "Example Brand", "Grid", "XY", "40", "1180", "", "0.2", "210", "50",
                    "paper", "Author et al. 2020", "10.xxxx/yyyy", "1", "example: delete this row"])
    print("✅ Literature templates created:")
    print(f"   · calibration/literatura_solido.csv   ({len(COLS_SOLIDO)} columns)")
    print(f"   · calibration/literatura_relleno.csv  ({len(COLS_RELLENO)} columns)")
    print("   Fill them in, then:")
    print("     python calibrate.py --literature      -> materials/<material>.json")


# ---------------------------------------------------------------- PLANTILLA + EJEMPLO
def generar_plantilla():
    """Crea calibration/ensayos.json de ejemplo, para ver el formato."""
    cal = os.path.join(RAIZ, "calibration")
    os.makedirs(cal, exist_ok=True)

    plan = {
        "material_base": "materials/pla.json",
        "salida_material": "materials/pla_calibrado.json",
        "_ayuda": ("Phase A: SOLID coupons of your filament on your printer. For each: 'config' = the "
                   "engine_config.json of a LAMINAX project of the coupon as you printed it (its STL, its "
                   "G-code, one grip fixed and the load on the other; laminax.py run writes it in the "
                   "results folder), the measured 'fuerza_rotura_N' and 'grupo': 'plano' (flat) or 'z' "
                   "(standing). 3 flat and 3 standing are enough; they are averaged and the scatter is "
                   "reported. Phase C: a validation part, with its 'config' and 'fuerza_rotura_N'. "
                   "Moduli are not measured."),
        "ensayos": [
            {"id": "A_plano_1", "fase": "A", "grupo": "plano", "config": "calibration/probeta_plana.json",
             "fuerza_rotura_N": 1850.0},
            {"id": "A_plano_2", "fase": "A", "grupo": "plano", "config": "calibration/probeta_plana.json",
             "fuerza_rotura_N": 1790.0},
            {"id": "A_z_1", "fase": "A", "grupo": "z", "config": "calibration/probeta_de_pie.json",
             "fuerza_rotura_N": 1100.0},
            {"id": "C_demo", "fase": "C", "config": "config_cmp_hook_grid20.json", "fuerza_rotura_N": 900.0,
             "_nota": "the validation part and its measured failure load"},
        ],
    }
    ruta = os.path.join(cal, "ensayos.json")
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)
    print("✅ Template written: calibration/ensayos.json")
    print("   Replace the configs and forces with those of your coupons and run:")
    print("     python calibrate.py --tests calibration/ensayos.json")


if __name__ == "__main__":
    main()
