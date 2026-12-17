"""
servidor.py  —  Interfaz local de LAMINAX
=========================================
Sirve la aplicación en http://127.0.0.1:8765 y guarda cada caso en .trabajo/projects/gui/<nombre>/. Solo escucha en
este ordenador: ni las piezas ni los resultados salen de él. El cálculo lo hace el mismo analizar.py
de siempre, sobre un config.json normal.

Uso:  python interfaz/servidor.py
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import numpy as np

AQUI = os.path.dirname(os.path.abspath(__file__))
MOTOR = os.path.dirname(AQUI)
sys.path.insert(0, MOTOR)
os.environ.setdefault("MPLBACKEND", "Agg")
import rutas  # noqa: E402  (fija la carpeta de trabajo y la caché JIT antes de lanzar nada)

CASOS = os.path.join(rutas.PROYECTOS, "gui")
ESTATICO = os.path.join(AQUI, "static")
PUERTO = int(os.environ.get("LAMINAX_PUERTO", "8765"))
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".png": "image/png", ".pdf": "application/pdf", ".json": "application/json", ".log": "text/plain; charset=utf-8",
         ".bin": "application/octet-stream", ".vtu": "application/octet-stream", ".csv": "text/csv; charset=utf-8"}

# Solo se atiende a este ordenador. Comprobar Host corta el DNS rebinding (una web ajena que hace
# que su dominio apunte a 127.0.0.1 para leer las respuestas). La cabecera propia en las escrituras
# obliga al navegador a pedir permiso (preflight) a cualquier otra web, y este servidor no lo da.
HOSTS_LOCALES = {f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}"}
CABECERA = "X-Laminax"

# Un solo trabajo a la vez (mallar o analizar): los dos usan mucha memoria.
_trabajo = {"proceso": None, "caso": None, "tipo": None}
_cerrojo = threading.Lock()


def _nombre_valido(nombre):
    n = re.sub(r"[^A-Za-z0-9_\-]", "_", (nombre or "").strip())[:60]
    if not n:
        raise ValueError("Pon un nombre al caso.")
    return n


def _dir_caso(nombre, crear=True):
    d = os.path.join(CASOS, _nombre_valido(nombre))
    if crear:
        os.makedirs(d, exist_ok=True)
    return d


def _stl_a_binario(ruta):
    """Deja el STL en binario: es el formato que leen la interfaz y regiones.py con índices estables."""
    with open(ruta, "rb") as f:
        cab = f.read(84)
    tam = os.path.getsize(ruta)
    if len(cab) == 84 and tam == 84 + 50 * struct.unpack("<I", cab[80:84])[0]:
        return
    import pyvista as pv
    m = pv.read(ruta).triangulate()
    if m.n_cells == 0:
        raise ValueError("El archivo no contiene triángulos: no parece un STL válido.")
    m.save(ruta, binary=True)


def _leer_stl(ruta):
    from regiones import area_triangulos, leer_stl_binario
    tri, _ = leer_stl_binario(ruta)
    if len(tri) == 0:
        raise ValueError("El STL está vacío.")
    v = tri.reshape(-1, 3)
    vol = abs(float(np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()) / 6.0)
    return {"triangulos": len(tri), "dimensiones_mm": np.round(np.ptp(v, axis=0), 2).tolist(),
            "volumen_mm3": round(vol, 1), "area_mm2": round(float(area_triangulos(tri).sum()), 1)}


def _declarado(txt, *claves):
    for c in claves:
        m = re.search(rf"(?m)^;\s*{c}\s*=\s*([^\n]+)$", txt)
        if m:
            return m.group(1).strip()
    return None


def _leer_gcode(ruta):
    from gcode import read_gcode_path_dense
    from relleno import detectar_patron, normalizar_patron
    p = read_gcode_path_dense(ruta, resolution=5.0)
    if p is None or len(p) == 0:
        raise ValueError("El archivo no tiene movimientos de extrusión: no parece un G-code.")
    pieza = p[p[:, 3] > 0]
    if len(pieza) == 0:
        raise ValueError("El G-code no tiene comentarios ;TYPE:, así que no se distingue pared, piel y relleno. "
                         "Actívalos en el slicer.")
    v = pieza[:, 4]
    t = pieza[:, 3]
    with open(ruta, "r", errors="ignore") as f:
        ini = f.read(300_000)
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 300_000))
        txt = ini + f.read()
    capa = _declarado(txt, "layer_height")
    if capa is None:
        m = re.search(r"(?m)^;\s*Layer height:\s*([0-9.]+)", txt)
        capa = m.group(1) if m else None
    from fabricacion import leer_metadatos_gcode
    masa_slicer, _, tiempo_s = leer_metadatos_gcode(ruta)
    patron = detectar_patron(ruta)
    celda, exacto = normalizar_patron(patron) if patron else (None, False)
    return {
        "dimensiones_mm": np.round(np.ptp(pieza[:, :3], axis=0), 2).tolist(),
        "volumen_mm3": round(float(v.sum()), 1),
        "masa_g": round(float(v.sum()) * 1.24e-3, 2),
        "masa_slicer_g": masa_slicer, "tiempo_s": tiempo_s,
        "pared_pct": round(100 * float(v[t == 1].sum() / v.sum()), 1),
        "piel_pct": round(100 * float(v[t == 2].sum() / v.sum()), 1),
        "relleno_pct": round(100 * float(v[t == 3].sum() / v.sum()), 1),
        "patron": patron, "celda": celda, "patron_exacto": exacto,
        "relleno_pedido": _declarado(txt, "sparse_infill_density", "fill_density", "infill_sparse_density"),
        "paredes": _declarado(txt, "wall_loops", "perimeters", "wall_line_count"),
        "capas_sup": _declarado(txt, "top_shell_layers", "top_solid_layers", "top_layers"),
        "capas_inf": _declarado(txt, "bottom_shell_layers", "bottom_solid_layers", "bottom_layers"),
        "altura_capa": capa,
    }


def _comparar(stl, gc):
    """¿Son la misma pieza? Compara dimensiones ordenadas (la pieza puede estar girada en la cama)."""
    w = 0.4
    a = np.sort(np.array(stl["dimensiones_mm"], float))
    b = np.sort(np.array(gc["dimensiones_mm"], float) + w)
    r = b / np.maximum(a, 1e-6)
    uniforme = r.max() / r.min() < 1.06
    if uniforme and abs(r.mean() - 1) <= 0.02:
        return {"estado": "ok", "mensaje": "El STL y el G-code tienen las mismas dimensiones."}
    if uniforme:
        return {"estado": "aviso", "mensaje": f"El G-code está impreso a escala ×{r.mean():.2f} respecto al STL. "
                                              "El análisis usará el tamaño impreso."}
    return {"estado": "dudoso", "mensaje": "Las dimensiones no encajan: "
            f"STL {stl['dimensiones_mm']} mm y G-code {gc['dimensiones_mm']} mm. ¿Son la misma pieza?"}


def _estado_caso(nombre):
    d = _dir_caso(nombre, crear=False)
    r = {"nombre": _nombre_valido(nombre), "stl": None, "gcode": None, "comparacion": None, "interfaz": None}
    stl, gc = os.path.join(d, "pieza.stl"), os.path.join(d, "pieza.gcode")
    if os.path.exists(stl):
        r["stl"] = _leer_stl(stl)
    if os.path.exists(gc):
        r["gcode"] = _leer_gcode(gc)
    if r["stl"] and r["gcode"]:
        r["comparacion"] = _comparar(r["stl"], r["gcode"])
    ruta = os.path.join(d, "interfaz.json")
    if os.path.exists(ruta):
        with open(ruta) as f:
            r["interfaz"] = json.load(f)
    return r


# Modos de malla de la interfaz -> parámetros del motor. El tope de elementos protege la memoria
# en piezas grandes; en «Fina» se sube para que afinar sirva de algo.
MODOS_MALLA = {"rapida": (2, 60_000), "auto": (3, 150_000), "fina": (5, 450_000)}


def _bloque_malla(m):
    modo = m.get("modo", "auto")
    orden = 1 if int(m.get("orden", 2)) == 1 else 2
    if modo == "personalizada":
        b = {"orden_elemento": orden, "nivel_malla": 3, "presupuesto_tets": int(m.get("tope", 150_000))}
        if m.get("arista_mm"):
            b["objetivo_malla_mm"] = max(0.2, float(m["arista_mm"]))
    else:
        nivel, tope = MODOS_MALLA.get(modo, MODOS_MALLA["auto"])
        b = {"orden_elemento": orden, "nivel_malla": nivel, "presupuesto_tets": tope}
    b["orientar_como_impresion"] = False
    return b


def _escribir_config(nombre, estado):
    """Traduce lo elegido en la interfaz a un config.json normal del motor."""
    n = _nombre_valido(nombre)
    base = f"CASOS/{n}"
    anclajes, fuerzas = [], []
    for c in estado.get("condiciones", []):
        if not c.get("triangulos"):
            continue
        if c["tipo"] == "apoyo":
            anclajes.append({"nombre": c["nombre"], "tipo": "region", "triangulos": c["triangulos"],
                             "union": {"tipo": "ideal"}})
        else:
            fuerzas.append({"nombre": c["nombre"], "tipo": "region", "triangulos": c["triangulos"],
                            "vector_N": c["vector_N"]})
    r = estado.get("revision", {})
    cfg = {
        "archivos": {"input_gcode": f"{base}/pieza.gcode", "input_stl": f"{base}/pieza.stl",
                     "output_report": f"{base}/reporte_resultados.json",
                     "output_xdmf": f"{base}/resultados_mecanicos.xdmf", "output_pdf": f"{base}/informe.pdf"},
        "fabricacion": {"densidad_g_cm3": 1.24, "precio_filamento_eur_kg": 20.0, "coste_maquina_eur_h": 0.5,
                        "coste_fijo_eur": 0.0, "margen": 0.0},
        "informe": {"empresa": "LAMINAX", "cliente": r.get("cliente", ""), "proyecto": n,
                    "referencia": n, "revision": "A", "ingeniero": "", "logo_path": "",
                    "fos_objetivo": float(r.get("fos_objetivo", 2.0))},
        "malla": _bloque_malla(estado.get("malla", {})),
        "condiciones_contorno": {"anclajes": anclajes, "fuerzas": fuerzas},
        "carga_termica": {"activar": False, "delta_T_Celsius": -40.0},
    }
    d = _dir_caso(n)
    with open(os.path.join(d, "config.json"), "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    with open(os.path.join(d, "interfaz.json"), "w") as f:
        json.dump(estado, f, ensure_ascii=False)


def _lanzar(nombre, tipo, material=None, comprobar=False):
    n = _nombre_valido(nombre)
    with _cerrojo:
        p = _trabajo["proceso"]
        if p is not None and p.poll() is None:
            que = "un mallado" if _trabajo["tipo"] == "malla" else "un análisis"
            raise ValueError(f"Ya hay {que} en marcha ({_trabajo['caso']}).")
        d = _dir_caso(n, crear=False)
        if not os.path.exists(os.path.join(d, "config.json")):
            raise ValueError("Falta la configuración del caso.")
        cfg = f"CASOS/{n}/config.json"
        if tipo == "malla":
            cmd = ["prepara_pieza.py", "--config", cfg]
            log = open(os.path.join(d, "malla.log"), "w")
        else:
            for f_ in ("reporte_resultados.json", "informe.pdf", "resultados_web.bin", "convergencia_malla.json"):
                if os.path.exists(os.path.join(d, f_)):
                    os.remove(os.path.join(d, f_))
            cmd = ["analizar.py", "--config", cfg, "--mat", f"MATERIALES/{material}", "--reusar-malla"]
            if comprobar:
                cmd.append("--comprobar-malla")
            log = open(os.path.join(d, "analisis.log"), "w")
        _trabajo["proceso"] = subprocess.Popen([sys.executable, "-u"] + cmd, cwd=MOTOR, stdout=log,
                                               stderr=subprocess.STDOUT, start_new_session=True)
        _trabajo["caso"], _trabajo["tipo"] = n, tipo


def _en_marcha(n, tipo):
    p = _trabajo["proceso"]
    return _trabajo["caso"] == n and _trabajo["tipo"] == tipo and p is not None and p.poll() is None


def _config(n):
    with open(os.path.join(_dir_caso(n, crear=False), "config.json")) as f:
        return json.load(f)


def _ruta_malla(n):
    from cache_caso import ruta
    try:
        r = ruta(_config(n), "malla_web.bin")
    except (OSError, ValueError, KeyError):
        return None
    return r if os.path.exists(r) else None


def _estado_malla(nombre):
    n = _nombre_valido(nombre)
    d = _dir_caso(n, crear=False)
    r = {"en_marcha": _en_marcha(n, "malla"), "lista": False, "meta": None, "error": None, "paso": ""}
    ruta = _ruta_malla(n)
    if ruta:
        from exportar_web import leer_cabecera
        r["lista"], r["meta"] = True, leer_cabecera(ruta)["meta"]
    elif not r["en_marcha"] and os.path.exists(os.path.join(d, "malla.log")):
        with open(os.path.join(d, "malla.log"), errors="ignore") as f:
            texto = f.read()
        if "Pieza preparada" not in texto and texto.strip():
            lineas = [l for l in texto.splitlines() if l.strip() and not l.startswith("ld:")]
            r["error"] = "\n".join(lineas[-10:])
    if r["en_marcha"]:
        with open(os.path.join(d, "malla.log"), errors="ignore") as f:
            texto = f.read()
        r["paso"] = "Mallando la pieza" if "Material:" not in texto else "Leyendo el material del G-code"
    return r


def _progreso(nombre):
    n = _nombre_valido(nombre)
    d = _dir_caso(n, crear=False)
    p = _trabajo["proceso"] if _trabajo["caso"] == n and _trabajo["tipo"] == "analisis" else None
    en_marcha = _en_marcha(n, "analisis")
    texto = ""
    ruta = os.path.join(d, "analisis.log")
    if os.path.exists(ruta):
        with open(ruta, errors="ignore") as f:
            texto = f.read()
    paso = "Preparando"
    for clave, etiqueta in (("PASO 1/3", "Mallando la pieza y leyendo el material"), ("PASO 2/3", "Resolviendo"),
                            ("COMPROBANDO MALLA", "Repitiendo con una malla ×1,5"),
                            ("PASO 3/3", "Generando el informe"), ("CONTROL DE CALIDAD", "Comprobando el resultado")):
        if clave in texto:
            paso = etiqueta
    r = {"en_marcha": en_marcha, "paso": paso, "resultado": None, "error": None}
    rep = os.path.join(d, "reporte_resultados.json")
    if not en_marcha:
        if os.path.exists(rep):
            with open(rep) as f:
                rj = json.load(f)
            x = rj["resultados"]
            pngs = []
            carpeta = os.path.join(d, "render")
            for png, tit in (("render_setup.png", "Caso de carga"), ("render_vm_iso.png", "Tensión"),
                             ("render_tw_iso.png", "Índice de fallo"), ("render_u_iso.png", "Desplazamiento")):
                if os.path.exists(os.path.join(carpeta, png)):
                    pngs.append({"titulo": tit, "url": f"/casos/{n}/render/{png}"})
            r["resultado"] = _resumen_resultado(n, d, rj, pngs)
        elif p is not None or texto:
            lineas = [l for l in texto.splitlines() if l.strip() and not l.startswith("ld:")]
            r["error"] = "\n".join(lineas[-12:]) or "El análisis terminó sin resultado."
    return r


def _veredicto(fos_p, fos_r, objetivo):
    """La misma regla que el informe PDF (informe.py)."""
    cumple = fos_p >= max(objetivo, 1.0)
    reservas = cumple and fos_r < max(objetivo, 1.0)
    if not cumple:
        return "NO APTA", "mal"
    if reservas:
        return "APTA CON RESERVAS", "aviso"
    if fos_p <= objetivo * 1.10:
        return "APTA (AL LÍMITE)", "aviso"
    return "APTA", "ok"


def _resumen_resultado(n, d, rj, pngs):
    from regiones import MarcoSTL
    x, m, cc = rj["resultados"], rj["modelo"], rj["caso_carga"]
    cfg = _config(n)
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
        modo = "Daño en el relleno: rotura local de sus líneas"
    elif h.get("hashin_despegue_capas", 0) > h.get("hashin_rotura_hilo", 0):
        modo = "Delaminación: despegue entre capas"
    else:
        modo = "Rotura del cordón de material"
    carga = sum(float(np.linalg.norm(f.get("vector_N", [0, 0, 0]))) for f in cc.get("fuerzas", []))
    conv = None
    ruta_conv = os.path.join(d, "convergencia_malla.json")
    if os.path.exists(ruta_conv):
        with open(ruta_conv) as f:
            conv = json.load(f)
    eq = rj.get("verificacion_equilibrio", {})
    sol = rj["solver"]
    al = m.get("alineacion_stl_gcode", {})
    web = os.path.join(d, "resultados_web.bin")
    return {
        "veredicto": estado, "clase": clase, "fos_objetivo": objetivo,
        "fos": x["factor_seguridad_minimo"], "saturado": x["factor_seguridad_saturado"],
        "fos_paredes": x["factor_seguridad_paredes_pieles"], "fos_relleno": x["factor_seguridad_relleno"],
        "fos_apoyos": x["factor_seguridad_zona_apoyos"], "fos_pico": x.get("factor_seguridad_pico_local"),
        "radio_critico_mm": x.get("radio_critico_mm"), "flecha_mm": x["desplazamiento_total_max_mm"],
        "rotura_N": x["carga_rotura_estimada_N"], "vm_max": x["tension_von_mises_max_MPa"],
        "vm_p99": x.get("tension_von_mises_estructural_p99_MPa"), "carga_N": round(carga, 1),
        "rigidez_N_mm": round(carga / x["desplazamiento_total_max_mm"], 1) if x["desplazamiento_total_max_mm"] > 0 else None,
        "modo_fallo": modo, "punto_critico": punto, "alertas": rj["alertas"], "imagenes": pngs,
        "patron": sol["patron_infill"], "patron_fuente": sol.get("patron_fuente"), "angulo_relleno": sol.get("angulo_relleno_deg"),
        "tets": m["n_elementos"], "tipo_elemento": m.get("tipo_elemento"), "h_mm": m.get("tamano_elemento_mm"),
        "calidad_malla": m.get("calidad_malla"), "alineacion_mm": al.get("error_medio_mm"), "alineacion_deg": al.get("rotacion_deg"),
        "equilibrio": eq, "solver": {"metodo": sol.get("metodo"), "iteraciones": sol.get("iteraciones_cg"), "convergido": sol.get("convergido")},
        "anclajes": [a["nombre"] for a in cc.get("anclajes", [])],
        "fuerzas": [{"nombre": f_["nombre"], "vector_N": f_.get("vector_N")} for f_ in cc.get("fuerzas", [])],
        "convergencia": conv, "version": rj["motor"]["version"],
        "pdf": f"/casos/{n}/informe.pdf" if os.path.exists(os.path.join(d, "informe.pdf")) else None,
        "web": f"/casos/{n}/resultados_web.bin" if os.path.exists(web) else None,
        "vtu": f"/casos/{n}/resultados.vtu" if os.path.exists(os.path.join(d, "resultados.vtu")) else None,
        "csv": f"/api/csv?nombre={n}",
    }


def _csv(nombre):
    n = _nombre_valido(nombre)
    d = _dir_caso(n, crear=False)
    with open(os.path.join(d, "reporte_resultados.json")) as f:
        r = _resumen_resultado(n, d, json.load(f), [])
    filas = [("caso", n), ("veredicto", r["veredicto"]), ("fos_objetivo", r["fos_objetivo"]),
             ("fos_paredes_pieles", r["fos_paredes"]), ("fos_relleno", r["fos_relleno"]),
             ("fos_pico_local", r["fos_pico"]), ("fos_junto_apoyos", r["fos_apoyos"]),
             ("flecha_max_mm", r["flecha_mm"]), ("carga_aplicada_N", r["carga_N"]),
             ("primer_fallo_local_N", r["rotura_N"]), ("rigidez_aparente_N_mm", r["rigidez_N_mm"]),
             ("von_mises_max_MPa", r["vm_max"]), ("modo_de_fallo", r["modo_fallo"]),
             ("punto_critico_mm", " ".join(map(str, r["punto_critico"] or []))),
             ("patron_relleno", r["patron"]), ("elementos", r["tets"]), ("tamano_elemento_mm", r["h_mm"]),
             ("reaccion_N", r["equilibrio"].get("reaccion_total_N")), ("version_motor", r["version"])]
    if r["convergencia"] and r["convergencia"].get("ok"):
        filas += [("variacion_malla_despl_pct", r["convergencia"]["variacion_despl_pct"]),
                  ("variacion_malla_fos_pct", r["convergencia"]["variacion_fos_pct"])]
    esc = lambda v: '"' + str(v).replace('"', '""') + '"' if any(c in str(v) for c in ',"\n') else str(v)
    return ("magnitud,valor\n" + "".join(f"{k},{esc(v)}\n" for k, v in filas)).encode()


class Manejador(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, datos, codigo=200):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _fichero(self, ruta, raiz):
        real = os.path.realpath(ruta)
        if not real.startswith(os.path.realpath(raiz) + os.sep) or not os.path.isfile(real):
            self.send_error(404)
            return
        with open(real, "rb") as f:
            cuerpo = f.read()
        self.send_response(200)
        self.send_header("Content-Type", TIPOS.get(os.path.splitext(real)[1], "application/octet-stream"))
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuerpo(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def _permitido(self, escritura):
        if self.headers.get("Host", "") not in HOSTS_LOCALES:
            return False
        origen = self.headers.get("Origin")
        if origen and origen not in {f"http://{h}" for h in HOSTS_LOCALES}:
            return False
        return not escritura or self.headers.get(CABECERA) == "1"

    def do_GET(self):
        if not self._permitido(escritura=False):
            return self.send_error(403)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/":
                return self._fichero(os.path.join(ESTATICO, "index.html"), ESTATICO)
            if u.path.startswith("/static/"):
                return self._fichero(os.path.join(ESTATICO, unquote(u.path[8:])), ESTATICO)
            if u.path.startswith("/casos/"):
                return self._fichero(os.path.join(CASOS, unquote(u.path[7:])), CASOS)
            if u.path == "/api/casos":
                os.makedirs(CASOS, exist_ok=True)
                return self._json(sorted(n for n in os.listdir(CASOS) if os.path.isdir(os.path.join(CASOS, n))))
            if u.path == "/api/caso":
                return self._json(_estado_caso(q["nombre"][0]))
            if u.path == "/api/materiales":
                # Solo materiales de trabajo: ni el heredado ni el de la comparativa
                omitir = {"pla_generico.json", "pla_filasim_iso.json", "celdas_relleno.json"}
                return self._json(sorted(f for f in os.listdir(os.path.join(MOTOR, "MATERIALES"))
                                         if f.endswith(".json") and f not in omitir))
            if u.path == "/api/progreso":
                return self._json(_progreso(q["nombre"][0]))
            if u.path == "/api/malla":
                return self._json(_estado_malla(q["nombre"][0]))
            if u.path == "/api/malla_bin":
                ruta = _ruta_malla(_nombre_valido(q["nombre"][0]))
                if not ruta:
                    return self.send_error(404)
                return self._fichero(ruta, rutas.CASOS)
            if u.path == "/api/csv":
                cuerpo = _csv(q["nombre"][0])
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{_nombre_valido(q["nombre"][0])}.csv"')
                self.send_header("Content-Length", str(len(cuerpo)))
                self.end_headers()
                return self.wfile.write(cuerpo)
            self.send_error(404)
        except (ValueError, OSError, KeyError) as e:
            self._json({"error": str(e)}, 400)

    def do_POST(self):
        if not self._permitido(escritura=True):
            return self.send_error(403)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path == "/api/subir":
                tipo = q["tipo"][0]
                if tipo not in ("stl", "gcode"):
                    raise ValueError("Tipo de archivo desconocido.")
                d = _dir_caso(q["nombre"][0])
                destino = os.path.join(d, f"pieza.{tipo}")
                previo = destino + ".previo"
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
                    raise ValueError(str(e))
                if os.path.exists(previo):
                    os.remove(previo)
                return self._json(_estado_caso(q["nombre"][0]))
            if u.path == "/api/guardar":
                d = json.loads(self._cuerpo())
                _escribir_config(q["nombre"][0], d)
                return self._json({"ok": True})
            if u.path == "/api/analizar":
                d = json.loads(self._cuerpo())
                _lanzar(q["nombre"][0], "analisis", os.path.basename(d.get("material", "pla.json")),
                        bool(d.get("comprobar_malla")))
                return self._json({"ok": True})
            if u.path == "/api/mallar":
                _lanzar(q["nombre"][0], "malla")
                return self._json({"ok": True})
            if u.path == "/api/cancelar":
                p = _trabajo["proceso"]
                if p is not None and p.poll() is None:
                    os.killpg(p.pid, signal.SIGTERM)
                return self._json({"ok": True})
            self.send_error(404)
        except (ValueError, OSError, KeyError, json.JSONDecodeError) as e:
            self._json({"error": str(e)}, 400)


if __name__ == "__main__":
    os.makedirs(CASOS, exist_ok=True)
    print(f"LAMINAX: abre http://127.0.0.1:{PUERTO} en el navegador (Ctrl+C para cerrar)", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PUERTO), Manejador).serve_forever()
