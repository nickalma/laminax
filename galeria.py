"""
galeria.py  —  Regenera los casos publicados y RESULTADOS/ejemplos/resumen.json
===============================================================================
Cada caso se analiza con la malla por defecto y se repite una vez con aristas ×1.5, para informar
de cuánto cambia el resultado. Los números de la web deben salir SIEMPRE de aquí.

Uso:  python galeria.py               (todos)
      python galeria.py hanger        (uno)
      python galeria.py --solo-malla  (repite solo la comparación de malla)
"""
import json
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cache_caso import ruta as ruta_cache

PY = sys.executable
AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import rutas  # noqa: E402
MAT = "MATERIALES/pla.json"
CASOS = {
    "hanger": ("Soporte de pared", "100 N colgados", "config_ej_hanger.json"),
    "bracket": ("Escuadra en L", "500 N de estante", "config_ej_bracket.json"),
    "perfil_1515": ("Perfil 15x15", "50 N lateral", "config_ej_perfil_1515.json"),
    "brazo_dron": ("Brazo de dron", "50 N de motor", "config_ej_brazo_dron.json"),
    "robot_union1": ("Robot eslabón 1", "50 N en extremo", "config_ej_robot_union1.json"),
    "robot_union2": ("Robot eslabón 2", "50 N en horquilla", "config_ej_robot_union2.json"),
    "conector": ("Conector 3 vías", "100 N en la boca libre", "config_ej_conector.json"),
}


def _sub(*cmd):
    r = subprocess.run([PY] + list(cmd), cwd=AQUI, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout)[-600:])


def _resuelve_grueso(cfg, h_principal):
    """Mismo caso con aristas ×1.5. El nivel de malla no sirve: en piezas grandes manda el tope de
    elementos y dos niveles dan la misma malla. Devuelve None si esa malla no se puede construir."""
    with open(os.path.join(AQUI, cfg)) as f:
        c = json.load(f)
    # h es el tamaño medio; en superficie la arista es ~1.6·h con la gradación de tetgen
    c["malla"]["objetivo_malla_mm"] = round(1.5 * 1.6 * h_principal, 2)
    with tempfile.TemporaryDirectory() as tmp:
        for k, n in (("output_report", "r.json"), ("output_xdmf", "r.xdmf"), ("output_pdf", "r.pdf")):
            c["archivos"][k] = os.path.join(tmp, n)
        ruta = os.path.join(tmp, "c.json")
        with open(ruta, "w") as f:
            json.dump(c, f)
        try:
            _sub("prepara_pieza.py", "--config", ruta)
            _sub("resuelve.py", "--config", ruta, "--mat", MAT)
        except RuntimeError as e:
            print(f"    malla gruesa no disponible: {str(e)[-120:]}", flush=True)
            return None
        with open(c["archivos"]["output_report"]) as f:
            res = json.load(f)["resultados"]
        res["_tets"] = int(np.load(ruta_cache(c, "funciones_datos.npz"))["n_tetraedros"])
        return res


def _variacion(a, b):
    return round(100.0 * abs(a - b) / max(abs(b), 1e-9), 1)


def analizar_caso(clave):
    nombre, caso, cfg = CASOS[clave]
    print(f"== {clave}", flush=True)
    _sub("analizar.py", "--config", cfg, "--mat", MAT)
    with open(os.path.join(AQUI, cfg)) as f:
        ruta = json.load(f)["archivos"]["output_report"]
    with open(os.path.join(AQUI, ruta)) as f:
        rep = json.load(f)
    r = rep["resultados"]
    with open(os.path.join(AQUI, cfg)) as f:
        z = np.load(ruta_cache(json.load(f), "funciones_datos.npz"))
    sat = r.get("factor_seguridad_saturado")
    fila = {
        "nombre": nombre, "caso": caso,
        "despl_mm": r["desplazamiento_total_max_mm"],
        "fos": "≥15" if sat else f"{r['factor_seguridad_minimo']:.2f}",
        "fos_minimo": r["factor_seguridad_minimo"],
        "fos_paredes_pieles": r["factor_seguridad_paredes_pieles"],
        "fos_relleno": r["factor_seguridad_relleno"],
        "fos_zona_apoyos": r["factor_seguridad_zona_apoyos"],
        "carga_rotura_N": r["carga_rotura_estimada_N"],
        "vm_p99_MPa": r["tension_von_mises_estructural_p99_MPa"],
        "patron": rep["solver"]["patron_infill"], "patron_fuente": rep["solver"]["patron_fuente"],
        "angulo_relleno_deg": rep["solver"]["angulo_relleno_deg"],
        "densidad_pieza": round(float(z["densidad_pieza"]), 3),
        "rho_relleno": round(float(z["rho_relleno"]), 3),
        "tets": int(z["n_tetraedros"]), "h_mm": round(float(z["voxel_size_usado"]), 2),
        "alineacion_mm": round(float(z["align_err_mm"]), 2),
        "equilibrio_pct": rep["verificacion_equilibrio"]["error_relativo_pct"],
        "alertas": rep["alertas"],
    }
    fila.update(comparar_malla(clave, fila))
    print("   ", {k: fila[k] for k in ("despl_mm", "fos", "fos_paredes_pieles", "fos_relleno", "patron",
                                       "angulo_relleno_deg", "tets", "tets_malla_gruesa",
                                       "variacion_malla_despl_pct", "variacion_malla_fos_pct")}, flush=True)
    return fila


def comparar_malla(clave, fila):
    grueso = _resuelve_grueso(CASOS[clave][2], fila["h_mm"])
    if grueso is None:
        return {"tets_malla_gruesa": None, "variacion_malla_despl_pct": None, "variacion_malla_fos_pct": None}
    return {"tets_malla_gruesa": grueso["_tets"],
            "variacion_malla_despl_pct": _variacion(grueso["desplazamiento_total_max_mm"], fila["despl_mm"]),
            "variacion_malla_fos_pct": _variacion(grueso["factor_seguridad_minimo"], float(fila["fos_minimo"]))}


def main():
    ruta = os.path.join(rutas.RESULTADOS, "ejemplos", "resumen.json")
    if "--solo-malla" in sys.argv:
        with open(ruta) as f:
            res = json.load(f)
        for clave, fila in res.items():
            fila.setdefault("fos_minimo", fila["fos_paredes_pieles"] if fila["fos_paredes_pieles"] < fila["fos_relleno"] else fila["fos_relleno"])
            fila.update(comparar_malla(clave, fila))
            print(f"   {clave}: {fila['tets']} -> {fila['tets_malla_gruesa']} tets | despl {fila['variacion_malla_despl_pct']} % | FoS {fila['variacion_malla_fos_pct']} %", flush=True)
            with open(ruta, "w") as f:
                json.dump(res, f, indent=1, ensure_ascii=False)
        return
    res = {}
    if os.path.exists(ruta) and len(sys.argv) > 1:
        with open(ruta) as f:
            res = json.load(f)
    for clave in (sys.argv[1:] or CASOS):
        res[clave] = analizar_caso(clave)
        with open(ruta, "w") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
    print("✅ Galería regenerada", flush=True)


if __name__ == "__main__":
    main()
