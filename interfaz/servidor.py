"""
servidor.py  —  Interfaz local de LAMINAX
=========================================
Sirve la aplicación en http://127.0.0.1:8765. Cada caso de la interfaz es un proyecto normal:

    .trabajo/projects/gui/<nombre>/
        project.laminax.json   el mismo formato que la línea de comandos (ajustes.py)
        part.stl, part.gcode   lo que se subió (el STL siempre en binario: los índices de las caras)
        gui.json               solo estado de la interfaz (ángulos de selección)
        job.log                salida del último mallado o análisis
        results/               salidas (results.output_dir = "results")

Mallar y analizar lanzan `laminax.py mesh|run <proyecto>`: exactamente el mismo camino que la línea
de comandos (validación, comprobaciones previas, analizar.py). Solo escucha en este ordenador: ni las
piezas ni los resultados salen de él. Lo que ve el usuario va en inglés.

Uso:  python laminax.py gui      (o python interfaz/servidor.py)
"""
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.dirname(AQUI)
sys.path.insert(0, MOTOR)
os.environ.setdefault("MPLBACKEND", "Agg")
import rutas  # noqa: E402  (fija la carpeta de trabajo y la caché JIT antes de lanzar nada)
import ajustes  # noqa: E402
import comprobaciones  # noqa: E402

CASOS = os.path.join(rutas.PROYECTOS, "gui")
ESTATICO = os.path.join(AQUI, "static")
FUENTES = os.path.join(os.path.dirname(AQUI), "recursos", "fuentes")   # IBM Plex (OFL), las del informe PDF
PUERTO = int(os.environ.get("LAMINAX_PUERTO", "8765"))
PROYECTO = "project.laminax.json"
ARCHIVO = {"stl": "part.stl", "gcode": "part.gcode"}
MAX_SUBIDA = 512 * 1024 ** 2
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".pdf": "application/pdf", ".json": "application/json", ".log": "text/plain; charset=utf-8",
         ".bin": "application/octet-stream", ".vtu": "application/octet-stream", ".csv": "text/csv; charset=utf-8",
         ".stl": "application/octet-stream", ".ttf": "font/ttf"}

# Solo se atiende a este ordenador. Comprobar Host corta el DNS rebinding (una web ajena que hace
# que su dominio apunte a 127.0.0.1 para leer las respuestas). La cabecera propia en las escrituras
# obliga al navegador a pedir permiso (preflight) a cualquier otra web, y este servidor no lo da.
HOSTS_LOCALES = {f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}"}
CABECERA = "X-Laminax"

# Un solo trabajo a la vez (mallar o analizar): los dos usan mucha memoria.
_trabajo = {"proceso": None, "caso": None, "tipo": None}
_cerrojo = threading.Lock()


class ErrorUsuario(ValueError):
    """Error que se le enseña tal cual al usuario (en inglés)."""


# ----------------------------------------------------------------------------- casos
def _nombre_valido(nombre):
    n = re.sub(r"[^A-Za-z0-9_\-]", "_", (nombre or "").strip())[:60]
    if not n.strip("_"):
        raise ErrorUsuario("Give the case a name (letters, numbers, - and _).")
    return n


def _dir_caso(nombre, crear=False):
    d = os.path.join(CASOS, _nombre_valido(nombre))
    if crear:
        os.makedirs(d, exist_ok=True)
    elif not os.path.isdir(d):
        raise ErrorUsuario(f"There is no case called '{nombre}'.")
    return d


EJEMPLOS = os.path.join(rutas.MOTOR, "examples")


def _ejemplos():
    """Proyectos de examples/<nombre>/<nombre>.laminax.json."""
    if not os.path.isdir(EJEMPLOS):
        return []
    return sorted(n for n in os.listdir(EJEMPLOS) if os.path.isfile(os.path.join(EJEMPLOS, n, n + ".laminax.json")))


def _copiar_ejemplo(nombre):
    """Copia un ejemplo como caso de la interfaz (si ya existe, lo deja como está) y devuelve su nombre."""
    if nombre not in _ejemplos():
        raise ErrorUsuario(f"There is no example called '{nombre}'.")
    caso = "example_" + nombre
    d = os.path.join(CASOS, caso)
    if os.path.isfile(os.path.join(d, PROYECTO)):
        return caso
    origen = os.path.join(EJEMPLOS, nombre)
    with open(os.path.join(origen, nombre + ".laminax.json"), encoding="utf-8") as f:
        p = json.load(f)
    os.makedirs(d, exist_ok=True)
    shutil.copyfile(os.path.join(origen, p["geometry"]["stl"]), os.path.join(d, ARCHIVO["stl"]))
    shutil.copyfile(os.path.join(origen, p["print"]["gcode"]), os.path.join(d, ARCHIVO["gcode"]))
    p["name"] = caso
    p["geometry"]["stl"], p["print"]["gcode"] = ARCHIVO["stl"], ARCHIVO["gcode"]
    p.setdefault("results", {})["output_dir"] = "results"
    _escribir_proyecto(d, p)
    return caso


def _plantilla(nombre):
    p = ajustes.plantilla(nombre, ARCHIVO["stl"], ARCHIVO["gcode"])
    p["boundary_conditions"] = {"supports": [], "loads": []}
    p["results"] = {"target_safety_factor": 2.0, "output_dir": "results"}
    return p


def _leer_proyecto(d):
    with open(os.path.join(d, PROYECTO), encoding="utf-8") as f:
        return json.load(f)


def _escribir_proyecto(d, p):
    tmp = os.path.join(d, PROYECTO + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, os.path.join(d, PROYECTO))


def _salida(p, d):
    from laminax import carpeta_salida
    return carpeta_salida(p, os.path.join(d, PROYECTO))


# ----------------------------------------------------------------------------- errores con ruta
_RUTA = re.compile(r"^([a-z_]+(?:\.[A-Za-z_]+|\[\d+\])*|geometry/print|mesh)\s*:\s*(.*)$", re.S)


def _con_ruta(textos):
    """'mesh.surface_edge_mm: must be …' -> {"path": "mesh.surface_edge_mm", "message": "must be …"}."""
    out = []
    for t in textos:
        m = _RUTA.match(t)
        out.append({"path": m.group(1), "message": m.group(2)} if m else {"path": "", "message": t})
    return out


def _json_seguro(x):
    if isinstance(x, dict):
        return {k: _json_seguro(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_json_seguro(v) for v in x]
    if isinstance(x, np.ndarray):
        return x.tolist()
    if isinstance(x, np.generic):
        return x.item()
    return x


def _validar(d, p=None, solo_malla=False):
    """(proyecto completo o None, errores con ruta). `solo_malla`: sin mirar apoyos ni cargas."""
    p = _leer_proyecto(d) if p is None else p
    try:
        return ajustes.validar(p, d, solo_malla=solo_malla), []
    except ajustes.ErrorProyecto as e:
        return None, _con_ruta(e.errores)


def _comprobar(d):
    """Validación + comprobaciones previas + memoria: lo que la línea de comandos haría antes de mallar."""
    completo, errores = _validar(d)
    r = {"valid": False, "errors": errores, "warnings": [], "memory": None, "ram_total": comprobaciones.ram_total()}
    if completo is None:
        return r
    meta = _estado_malla(d, completo)["meta"]
    tets = meta["n_tets"] if meta else None
    try:
        err, av, info = comprobaciones.comprobar(completo, d, tets_previstos=tets)
    except Exception as e:     # una comprobación que revienta no debe impedir ver el resto
        _registrar(e)
        err, av, info = [], [f"Some pre-checks could not run ({type(e).__name__}); details in {rutas.REGISTRO_ERROR}"], {}
    r["errors"], r["warnings"] = _con_ruta(err), _con_ruta(av)
    r["valid"] = not err
    if "memoria_max" in info:
        r["memory"] = {"bytes": info["memoria_max"], "dof": info["gdl_max"], "from_mesh": bool(tets),
                       "elements": tets or completo["mesh"]["max_elements"]
                       or ajustes.NIVELES_MALLA[completo["mesh"]["level"]][1],
                       "order": completo["mesh"]["element_order"]}
    r["info"] = _json_seguro({k: v for k, v in info.items() if k not in ("memoria_max", "gdl_max")})
    return r


# ----------------------------------------------------------------------------- archivos de la pieza
def _stl_a_binario(ruta):
    """Deja el STL en binario: es el formato que leen la interfaz y regiones.py con índices estables."""
    with open(ruta, "rb") as f:
        cab = f.read(84)
    tam = os.path.getsize(ruta)
    if len(cab) == 84 and tam == 84 + 50 * struct.unpack("<I", cab[80:84])[0]:
        return
    try:
        tri, _ = comprobaciones.leer_stl(ruta)
    except ValueError as e:
        raise ErrorUsuario(f"This is not a valid STL: {e}.")
    if len(tri) == 0:
        raise ErrorUsuario("The STL has no triangles.")
    t = tri.astype("<f4")
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-30)
    reg = np.zeros(len(t), dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("a", "<u2")]))
    reg["n"], reg["v"] = n, t.reshape(-1, 9)
    with open(ruta, "wb") as f:
        f.write(b"LAMINAX binary STL".ljust(80, b" ") + struct.pack("<I", len(t)) + reg.tobytes())


def _leer_stl(ruta):
    from regiones import area_triangulos, leer_stl_binario
    tri, _ = leer_stl_binario(ruta)
    if len(tri) == 0:
        raise ErrorUsuario("The STL is empty.")
    v = tri.reshape(-1, 3)
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6.0)
    return {"triangles": len(tri), "size_mm": np.round(np.ptp(v, axis=0), 2).tolist(),
            "min_mm": np.round(v.min(0), 3).tolist(), "max_mm": np.round(v.max(0), 3).tolist(),
            "volume_mm3": round(vol, 1), "area_mm2": round(float(area_triangulos(tri).sum()), 1)}


def _declarado(txt, *claves):
    for c in claves:
        m = re.search(rf"(?m)^;\s*{c}\s*=\s*([^\n]+)$", txt)
        if m:
            return m.group(1).strip()
    return None


def _leer_gcode(ruta):
    from gcode import read_gcode_path_dense
    from relleno import detectar_patron, normalizar_patron
    from fabricacion import leer_metadatos_gcode
    p = read_gcode_path_dense(ruta, resolution=5.0)
    if p is None or len(p) == 0:
        raise ErrorUsuario("The file has no extrusion moves: it does not look like a G-code.")
    pieza = p[p[:, 3] > 0]
    if len(pieza) == 0:
        raise ErrorUsuario("The G-code has no ;TYPE: comments, so walls, skins and infill cannot be told apart. "
                           "Slice with Cura or an OrcaSlicer-family slicer, keeping their default comments.")
    v, t = pieza[:, 4], pieza[:, 3]
    with open(ruta, "r", errors="ignore") as f:
        ini = f.read(300_000)
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 300_000))
        txt = ini + f.read()
    capa = _declarado(txt, "layer_height")
    if capa is None:
        m = re.search(r"(?m)^;\s*Layer height:\s*([0-9.]+)", txt)
        capa = m.group(1) if m else None
    masa_slicer, _, tiempo_s = leer_metadatos_gcode(ruta)
    patron = detectar_patron(ruta)
    celda, exacto = normalizar_patron(patron) if patron else (None, False)
    return {
        "size_mm": np.round(np.ptp(pieza[:, :3], axis=0), 2).tolist(),
        "volume_mm3": round(float(v.sum()), 1),
        "slicer_mass_g": masa_slicer, "time_s": tiempo_s,
        "wall_pct": round(100 * float(v[t == 1].sum() / v.sum()), 1),
        "skin_pct": round(100 * float(v[t == 2].sum() / v.sum()), 1),
        "infill_pct": round(100 * float(v[t == 3].sum() / v.sum()), 1),
        "pattern": patron, "cell": celda, "pattern_exact": exacto,
        "infill_density": _declarado(txt, "sparse_infill_density", "fill_density", "infill_sparse_density"),
        "walls": _declarado(txt, "wall_loops", "perimeters", "wall_line_count"),
        "top_layers": _declarado(txt, "top_shell_layers", "top_solid_layers", "top_layers"),
        "bottom_layers": _declarado(txt, "bottom_shell_layers", "bottom_solid_layers", "bottom_layers"),
        "layer_height": capa,
    }


def _resumen_archivos(d, p):
    r = {"stl": None, "gcode": None, "file_errors": {}}
    for clave, sec, lector in (("stl", "geometry", _leer_stl), ("gcode", "print", _leer_gcode)):
        v = p.get(sec, {}).get(clave)
        if not isinstance(v, str):
            continue
        ruta = ajustes.resolver(v, d)
        if not os.path.isfile(ruta):
            continue
        try:
            r[clave] = lector(ruta)
        except (ErrorUsuario, ValueError) as e:
            r["file_errors"][f"{sec}.{clave}"] = str(e)
    return r


def _estado_caso(nombre):
    d = _dir_caso(nombre)
    p = _leer_proyecto(d)
    gui = {}
    if os.path.exists(os.path.join(d, "gui.json")):
        with open(os.path.join(d, "gui.json")) as f:
            gui = json.load(f)
    completo, errores = _validar(d, p)
    return {"name": os.path.basename(d), "project": p, "gui": gui, "errors": errores,
            **_resumen_archivos(d, p), "mesh": _estado_malla(d, None), "job": _estado_trabajo(d, 0)}


# ----------------------------------------------------------------------------- malla y trabajos
def _config_motor(d, completo):
    return ajustes.a_config_motor(completo, d, _salida(completo, d))


def _ruta_malla(d, completo=None):
    if completo is None:
        completo, _ = _validar(d, solo_malla=True)
    if completo is None:
        return None
    from cache_caso import ruta
    try:
        r = ruta(_config_motor(d, completo), "malla_web.bin")
    except (OSError, ValueError, KeyError):
        return None
    return r if os.path.exists(r) else None


def _estado_malla(d, completo):
    ruta = _ruta_malla(d, completo)
    if not ruta:
        return {"ready": False, "meta": None}
    from exportar_web import leer_cabecera
    return {"ready": True, "meta": leer_cabecera(ruta)["meta"]}


def _lanzar(nombre, tipo):
    d = _dir_caso(nombre)
    completo, errores = _validar(d, solo_malla=(tipo == "mesh"))
    if completo is None:
        raise ErrorUsuario("Fix the settings marked in red first."
                           + ("" if tipo == "mesh" else " (Meshing does not need supports or loads.)"))
    with _cerrojo:
        p = _trabajo["proceso"]
        if p is not None and p.poll() is None:
            raise ErrorUsuario(f"A {'mesh' if _trabajo['tipo'] == 'mesh' else 'analysis'} is already running "
                               f"({_trabajo['caso']}). Wait for it or cancel it.")
        salida = _salida(completo, d)
        if tipo == "run":
            for f_ in ("reporte_resultados.json", "informe.pdf", "resultados_web.bin", "convergencia_malla.json"):
                if os.path.exists(os.path.join(salida, f_)):
                    os.remove(os.path.join(salida, f_))
            with open(os.path.join(d, "last_run.json"), "w", encoding="utf-8") as f:
                json.dump(completo, f)
        log = open(os.path.join(d, "job.log"), "w", encoding="utf-8")
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        env.pop("LAMINAX_DEBUG", None)       # nunca tracebacks en la interfaz
        _trabajo["proceso"] = subprocess.Popen(
            [sys.executable, "-u", os.path.join(MOTOR, "laminax.py"), tipo, os.path.join(d, PROYECTO)],
            cwd=MOTOR, stdout=log, stderr=subprocess.STDOUT, start_new_session=True, env=env)
        log.close()
        _trabajo["caso"], _trabajo["tipo"] = os.path.basename(d), tipo


PASOS = (("STEP 1/3", "Meshing the part and reading the material"), ("Reusing the mesh", "Reusing the mesh"),
         ("STEP 2/3", "Solving"), ("MESH CHECK", "Repeating with a ×1.5 mesh"),
         ("STEP 3/3", "Writing the report"), ("QUALITY CHECK", "Checking the result"))


def _limpiar_log(texto):
    """Sin tracebacks ni ruido del enlazador: el detalle de un error va a .trabajo/last_error.log."""
    out, saltando = [], False
    for l in texto.splitlines():
        if l.startswith("Traceback (most recent call last)"):
            saltando = True
            continue
        if saltando:
            if l.startswith((" ", "\t")) or not l.strip():
                continue
            saltando = False
            out.append(f"✗ Internal error: {l.strip()} (details in {rutas.REGISTRO_ERROR})")
            continue
        if l.startswith("ld: warning") or "duplicate LC_RPATH" in l:
            continue
        out.append(l)
    return "\n".join(out)


def _estado_trabajo(d, desde):
    caso = os.path.basename(d)
    p = _trabajo["proceso"] if _trabajo["caso"] == caso else None
    en_marcha = p is not None and p.poll() is None
    ruta = os.path.join(d, "job.log")
    texto, fin = "", 0
    if os.path.exists(ruta):
        with open(ruta, "rb") as f:
            datos = f.read()
        fin = len(datos)
        corte = datos.rfind(b"\n") + 1 if en_marcha else fin     # solo líneas completas
        fin = corte
        texto = datos[min(desde, fin):fin].decode("utf-8", errors="replace")
        completo = datos[:fin].decode("utf-8", errors="replace")
    else:
        completo = ""
    paso = ""
    for clave, etiqueta in PASOS:
        if clave in completo:
            paso = etiqueta
    if _trabajo["tipo"] == "mesh" and p is not None:
        paso = "Reading the material from the G-code" if "Material" in completo else "Meshing the part"
    return {"running": en_marcha, "kind": _trabajo["tipo"] if p is not None else None,
            "exit_code": None if p is None or en_marcha else p.returncode,
            "step": paso, "log": _limpiar_log(texto), "offset": fin, "busy": _ocupado()}


def _ocupado():
    p = _trabajo["proceso"]
    return _trabajo["caso"] if p is not None and p.poll() is None else None


# ----------------------------------------------------------------------------- resultados
def _veredicto(fos_p, fos_r, objetivo):
    """La misma regla que el informe PDF (informe.py)."""
    cumple = fos_p >= max(objetivo, 1.0)
    reservas = cumple and fos_r < max(objetivo, 1.0)
    if not cumple:
        return ("FAILS", "mal") if fos_p < 1.0 else ("BELOW TARGET", "aviso")
    if reservas:
        return "PASSES WITH RESERVATIONS", "aviso"
    if fos_p <= objetivo * 1.10:
        return "PASSES (MARGINAL)", "aviso"
    return "PASSES", "ok"


def _resultado(nombre):
    d = _dir_caso(nombre)
    completo, _ = _validar(d)
    p = completo or _leer_proyecto(d)
    try:
        salida = _salida(p, d) if completo else os.path.join(d, "results")
    except (KeyError, TypeError):
        salida = os.path.join(d, "results")
    rep = os.path.join(salida, "reporte_resultados.json")
    if not os.path.exists(rep) or _ocupado() == os.path.basename(d):
        return None
    with open(rep, encoding="utf-8") as f:
        rj = json.load(f)
    r = _resumen_resultado(os.path.basename(d), salida, rj)
    anterior = os.path.join(d, "last_run.json")
    if os.path.exists(anterior) and completo is not None:
        with open(anterior, encoding="utf-8") as f:
            r["stale"] = json.load(f) != json.loads(json.dumps(completo))
    else:
        r["stale"] = False
    return r


def _url(n, nombre_fichero):
    return f"/api/file?name={n}&f={nombre_fichero}"


def _resumen_resultado(n, salida, rj):
    from regiones import MarcoSTL
    x, m, cc = rj["resultados"], rj["modelo"], rj["caso_carga"]
    with open(os.path.join(salida, "engine_config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    objetivo = float(cfg["informe"].get("fos_objetivo", 2.0))
    estado, clase = _veredicto(x["factor_seguridad_paredes_pieles"], x["factor_seguridad_relleno"], objetivo)
    crit = rj.get("analisis_punto_critico", {})
    xyz = crit.get("coordenadas_xyz_mm")
    punto = None
    marco = next((c["marco_stl"] for c in cc.get("anclajes", []) + cc.get("fuerzas", []) if c.get("marco_stl")), None)
    if xyz and marco:
        punto = MarcoSTL.desde_dict(marco).puntos(np.array([[xyz["X"], xyz["Y"], xyz["Z"]]]))[0].round(2).tolist()
    h = crit.get("valores_hashin_en_este_punto", {})
    if x["factor_seguridad_relleno"] < x["factor_seguridad_paredes_pieles"]:
        modo = "Infill damage: its lines break locally"
    elif h.get("hashin_despegue_capas", 0) > h.get("hashin_rotura_hilo", 0):
        modo = "Delamination: layers separate"
    else:
        modo = "Bead rupture: the deposited material breaks"
    carga = sum(float(np.linalg.norm(f.get("vector_N", [0, 0, 0]))) for f in cc.get("fuerzas", []))
    conv = None
    if os.path.exists(os.path.join(salida, "convergencia_malla.json")):
        with open(os.path.join(salida, "convergencia_malla.json")) as f:
            conv = json.load(f)
    eq, sol, al = rj.get("verificacion_equilibrio", {}), rj["solver"], m.get("alineacion_stl_gcode", {})
    existe = lambda f_: os.path.exists(os.path.join(salida, f_))
    pngs = [{"title": t, "url": _url(n, f"render/{f_}")} for f_, t in
            (("render_setup.png", "Load case"), ("render_vm_iso.png", "Stress"),
             ("render_tw_iso.png", "Failure index"), ("render_u_iso.png", "Displacement")) if existe(f"render/{f_}")]
    return {
        "verdict": estado, "class": clase, "target": objetivo,
        "fos": x["factor_seguridad_minimo"], "saturated": x["factor_seguridad_saturado"],
        "fos_walls": x["factor_seguridad_paredes_pieles"], "fos_infill": x["factor_seguridad_relleno"],
        "fos_supports": x["factor_seguridad_zona_apoyos"], "fos_peak": x.get("factor_seguridad_pico_local"),
        "critical_radius_mm": x.get("radio_critico_mm"), "deflection_mm": x["desplazamiento_total_max_mm"],
        "failure_load_N": x["carga_rotura_estimada_N"], "vm_max": x["tension_von_mises_max_MPa"],
        "vm_p99": x.get("tension_von_mises_estructural_p99_MPa"), "load_N": round(carga, 1),
        "stiffness_N_mm": round(carga / x["desplazamiento_total_max_mm"], 1) if x["desplazamiento_total_max_mm"] > 0 else None,
        "failure_mode": modo, "critical_point": punto, "alerts": rj["alertas"], "images": pngs,
        "pattern": sol["patron_infill"], "pattern_source": sol.get("patron_fuente"), "infill_angle": sol.get("angulo_relleno_deg"),
        "elements": m["n_elementos"], "element_type": m.get("tipo_elemento"), "h_mm": m.get("tamano_elemento_mm"),
        "mesh_quality": m.get("calidad_malla"), "alignment_mm": al.get("error_medio_mm"), "alignment_deg": al.get("rotacion_deg"),
        "reaction_N": eq.get("reaccion_total_N"), "equilibrium_ok": eq.get("equilibrio_ok"),
        "solver": {"method": sol.get("metodo"), "iterations": sol.get("iteraciones_cg"), "converged": sol.get("convergido")},
        "convergence": conv, "version": rj["motor"]["version"],
        "pdf": _url(n, "informe.pdf") if existe("informe.pdf") else None,
        "web": _url(n, "resultados_web.bin") if existe("resultados_web.bin") else None,
        "vtu": _url(n, "resultados.vtu") if existe("resultados.vtu") else None,
        "csv": f"/api/csv?name={n}",
    }


def _csv(nombre):
    r = _resultado(nombre)
    if r is None:
        raise ErrorUsuario("This case has no results yet.")
    filas = [("case", _nombre_valido(nombre)), ("verdict", r["verdict"]), ("target_safety_factor", r["target"]),
             ("fos_walls_skins", r["fos_walls"]), ("fos_infill", r["fos_infill"]),
             ("fos_local_peak", r["fos_peak"]), ("fos_near_supports", r["fos_supports"]),
             ("max_deflection_mm", r["deflection_mm"]), ("applied_load_N", r["load_N"]),
             ("first_local_failure_N", r["failure_load_N"]), ("apparent_stiffness_N_mm", r["stiffness_N_mm"]),
             ("von_mises_max_MPa", r["vm_max"]), ("failure_mode", r["failure_mode"]),
             ("critical_point_mm", " ".join(map(str, r["critical_point"] or []))),
             ("infill_pattern", r["pattern"]), ("elements", r["elements"]), ("element_size_mm", r["h_mm"]),
             ("support_reaction_N", r["reaction_N"]), ("engine_version", r["version"])]
    if r["convergence"] and r["convergence"].get("ok"):
        filas += [("mesh_x1.5_deflection_change_pct", r["convergence"]["variacion_despl_pct"]),
                  ("mesh_x1.5_fos_change_pct", r["convergence"]["variacion_fos_pct"])]
    esc = lambda v: '"' + str(v).replace('"', '""') + '"' if any(c in str(v) for c in ',"\n') else str(v)
    return ("quantity,value\n" + "".join(f"{k},{esc(v)}\n" for k, v in filas)).encode()


# ----------------------------------------------------------------------------- esquema de ajustes
def _esquema():
    mats = []
    for m in ajustes.materiales_disponibles():
        try:
            with open(os.path.join(MOTOR, "MATERIALES", m + ".json"), encoding="utf-8") as f:
                mats.append({"id": m, "name": json.load(f).get("nombre", m)})
        except (OSError, ValueError):
            mats.append({"id": m, "name": m})
    return {
        "sections": list(ajustes.SECCIONES),
        "settings": [{"section": a.seccion, "key": a.clave, "path": a.ruta, "type": a.tipo, "unit": a.unidad,
                      "default": a.defecto, "options": list(a.opciones), "min": a.minimo, "max": a.maximo,
                      "level": a.nivel, "help": a.ayuda, "required": a.obligatorio, "nullable": a.nulo}
                     for a in ajustes.AJUSTES],
        "joints": {k: list(v) for k, v in ajustes.CAMPOS_UNION.items()},
        "faces": list(ajustes.CARAS), "normals": list(ajustes.NORMALES),
        "materials": mats, "ram_total": comprobaciones.ram_total(),
        "mesh_levels": {k: v[1] for k, v in ajustes.NIVELES_MALLA.items()},
    }


def _registrar(e):
    try:
        with open(rutas.REGISTRO_ERROR, "w", encoding="utf-8") as f:
            f.write("interfaz/servidor.py\n\n" + "".join(traceback.format_exception(type(e), e, e.__traceback__)))
    except OSError:
        pass


# ----------------------------------------------------------------------------- HTTP
class Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _enviar(self, cuerpo, tipo, codigo=200, extra=()):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(cuerpo)

    def _json(self, datos, codigo=200):
        self._enviar(json.dumps(_json_seguro(datos), ensure_ascii=False).encode(), "application/json; charset=utf-8", codigo)

    def _fichero(self, ruta, raiz):
        real = os.path.realpath(ruta)
        if not real.startswith(os.path.realpath(raiz) + os.sep) or not os.path.isfile(real):
            return self._json({"error": "File not found."}, 404)
        with open(real, "rb") as f:
            self._enviar(f.read(), TIPOS.get(os.path.splitext(real)[1].lower(), "application/octet-stream"))

    def _cuerpo(self):
        n = int(self.headers.get("Content-Length", 0))
        if n > MAX_SUBIDA:
            raise ErrorUsuario(f"The file is larger than {MAX_SUBIDA // 1024 ** 2} MB.")
        return self.rfile.read(n)

    def _permitido(self, escritura):
        if self.headers.get("Host", "") not in HOSTS_LOCALES:
            return False
        origen = self.headers.get("Origin")
        if origen and origen not in {f"http://{h}" for h in HOSTS_LOCALES}:
            return False
        return not escritura or self.headers.get(CABECERA) == "1"

    def _atender(self, metodo):
        if not self._permitido(escritura=metodo == "POST"):
            return self._json({"error": "Forbidden."}, 403)
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            return (self._get if metodo == "GET" else self._post)(u.path, q)
        except (ErrorUsuario, ajustes.ErrorProyecto) as e:
            self._json({"error": str(e)}, 400)
        except (KeyError, json.JSONDecodeError) as e:
            self._json({"error": f"Bad request ({type(e).__name__}: {e})."}, 400)
        except Exception as e:     # nunca un traceback en el navegador
            _registrar(e)
            self._json({"error": f"Internal error: {type(e).__name__}: {e}. Details saved to {rutas.REGISTRO_ERROR}."}, 500)

    def do_GET(self):
        self._atender("GET")

    def do_POST(self):
        self._atender("POST")

    def _get(self, ruta, q):
        if ruta == "/":
            return self._fichero(os.path.join(ESTATICO, "index.html"), ESTATICO)
        if ruta.startswith("/static/"):
            return self._fichero(os.path.join(ESTATICO, unquote(ruta[8:])), ESTATICO)
        if ruta.startswith("/fonts/") and ruta.endswith(".ttf"):
            return self._fichero(os.path.join(FUENTES, unquote(ruta[7:])), FUENTES)
        if ruta == "/api/schema":
            return self._json(_esquema())
        if ruta == "/api/cases":
            os.makedirs(CASOS, exist_ok=True)
            return self._json(sorted(n for n in os.listdir(CASOS)
                                     if os.path.isfile(os.path.join(CASOS, n, PROYECTO))))
        if ruta == "/api/examples":
            return self._json(_ejemplos())
        if ruta == "/api/case":
            return self._json(_estado_caso(q["name"]))
        if ruta == "/api/check":
            return self._json(_comprobar(_dir_caso(q["name"])))
        if ruta == "/api/job":
            d = _dir_caso(q["name"])
            r = _estado_trabajo(d, int(q.get("from", 0)))
            if not r["running"]:
                r["mesh"] = _estado_malla(d, None)
            return self._json(r)
        if ruta == "/api/result":
            return self._json({"result": _resultado(q["name"])})
        if ruta == "/api/part.stl":
            d = _dir_caso(q["name"])
            return self._fichero(ajustes.resolver(_leer_proyecto(d)["geometry"]["stl"], d), d)
        if ruta == "/api/mesh.bin":
            d = _dir_caso(q["name"])
            r = _ruta_malla(d)
            if not r:
                return self._json({"error": "There is no mesh for the current settings."}, 404)
            return self._fichero(r, rutas.CASOS)
        if ruta == "/api/file":
            d = _dir_caso(q["name"])
            completo, _ = _validar(d)
            salida = _salida(completo, d) if completo else os.path.join(d, "results")
            return self._fichero(os.path.join(salida, q["f"]), salida)
        if ruta == "/api/csv":
            cuerpo = _csv(q["name"])
            return self._enviar(cuerpo, "text/csv; charset=utf-8",
                                extra=[("Content-Disposition", f'attachment; filename="{_nombre_valido(q["name"])}.csv"')])
        self._json({"error": "Not found."}, 404)

    def _post(self, ruta, q):
        if ruta == "/api/new" and q.get("example"):
            return self._json(_estado_caso(_copiar_ejemplo(q["example"])))
        if ruta == "/api/new":
            n = _nombre_valido(q["name"])
            d = os.path.join(CASOS, n)
            if os.path.exists(os.path.join(d, PROYECTO)):
                raise ErrorUsuario(f"A case called '{n}' already exists.")
            os.makedirs(d, exist_ok=True)
            _escribir_proyecto(d, _plantilla(n))
            return self._json(_estado_caso(n))
        if ruta == "/api/upload":
            tipo = q["kind"]
            if tipo not in ARCHIVO:
                raise ErrorUsuario("Unknown file kind.")
            d = _dir_caso(q["name"])
            destino = os.path.join(d, ARCHIVO[tipo])
            previo = destino + ".previous"
            if os.path.exists(destino):
                shutil.copy2(destino, previo)
            with open(destino, "wb") as f:
                f.write(self._cuerpo())
            try:
                if tipo == "stl":
                    _stl_a_binario(destino)
                    _leer_stl(destino)
                else:
                    _leer_gcode(destino)
            except Exception as e:
                # Un archivo malo no debe pisar el bueno que ya había
                if os.path.exists(previo):
                    os.replace(previo, destino)
                else:
                    os.remove(destino)
                if isinstance(e, ErrorUsuario):
                    raise
                raise ErrorUsuario(f"The file could not be read: {e}")
            if os.path.exists(previo):
                os.remove(previo)
            p = _leer_proyecto(d)
            sec = "geometry" if tipo == "stl" else "print"
            p.setdefault(sec, {})[tipo] = ARCHIVO[tipo]
            if tipo == "stl":    # los índices de las caras ya no corresponden a la pieza nueva
                for k in ("supports", "loads"):
                    for c in p.get("boundary_conditions", {}).get(k, []):
                        if isinstance(c.get("region"), dict) and c["region"].get("type") == "faces":
                            c["region"]["triangles"] = []
            _escribir_proyecto(d, p)
            return self._json(_estado_caso(q["name"]))
        if ruta == "/api/save":
            d = _dir_caso(q["name"])
            datos = json.loads(self._cuerpo() or b"{}")
            p, gui = datos.get("project"), datos.get("gui")
            if p is not None:
                if not isinstance(p, dict):
                    raise ErrorUsuario("The project must be a JSON object.")
                p["name"] = os.path.basename(d)
                _escribir_proyecto(d, p)
            if isinstance(gui, dict):
                with open(os.path.join(d, "gui.json"), "w") as f:
                    json.dump(gui, f)
            completo, errores = _validar(d)
            return self._json({"valid": completo is not None, "errors": errores, "mesh": _estado_malla(d, None)})
        if ruta in ("/api/mesh", "/api/run"):
            _lanzar(q["name"], ruta[5:])
            return self._json({"ok": True})
        if ruta == "/api/cancel":
            p = _trabajo["proceso"]
            if p is not None and p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
            return self._json({"ok": True})
        self._json({"error": "Not found."}, 404)


def servidor(puerto=PUERTO):
    os.makedirs(CASOS, exist_ok=True)
    return ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)


if __name__ == "__main__":
    s = servidor()
    print(f"LAMINAX: open http://127.0.0.1:{PUERTO} in your browser (Ctrl+C to stop)", flush=True)
    try:
        s.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
