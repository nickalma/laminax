"""
ajustes.py  —  Definición única de los ajustes de un proyecto LAMINAX
=====================================================================
Un proyecto es un archivo `*.laminax.json` (en inglés, porque lo ve el usuario) con las secciones de un
FEA tradicional:

    geometry · print · material · mesh · boundary_conditions · solver · results

Cada ajuste se define UNA vez aquí (tipo, unidad, valor por defecto, rango, nivel básico/avanzado y ayuda).
De esta tabla salen la validación, los mensajes de error, la ayuda de la interfaz y la referencia de la
documentación (`python laminax.py settings`).

El motor sigue leyendo su configuración interna de siempre (archivos, malla, condiciones_contorno...).
`a_config_motor()` traduce el proyecto a esa configuración y añade la sección `avanzado`, que sustituye
a las antiguas variables de entorno LAMINAX_* (siguen valiendo como atajo de desarrollo: ver `avanzado()`).
"""
import json
import os
from dataclasses import dataclass, field

AQUI = os.path.dirname(os.path.abspath(__file__))
VERSION_FORMATO = 1
SECCIONES = ("geometry", "print", "material", "mesh", "boundary_conditions", "solver", "results")


class ErrorProyecto(ValueError):
    """Proyecto inválido. `errores` es la lista completa de problemas, cada uno en una línea legible."""

    def __init__(self, errores):
        self.errores = list(errores)
        super().__init__("The project has problems:\n" + "\n".join(f"  - {e}" for e in self.errores))


@dataclass
class Ajuste:
    seccion: str
    clave: str
    tipo: str                    # float | int | bool | enum | path | text | vector3
    defecto: object
    ayuda: str
    unidad: str = ""
    nivel: str = "basic"         # basic | advanced
    opciones: tuple = ()
    minimo: float = None
    maximo: float = None
    obligatorio: bool = False
    nulo: bool = False           # None es válido (significa «automático»)
    extra: dict = field(default_factory=dict)

    @property
    def ruta(self):
        return f"{self.seccion}.{self.clave}"


A = Ajuste
AJUSTES = [
    # ---------------------------------------------------------------- geometry
    A("geometry", "stl", "path", None, "Part geometry (STL). Its shape is meshed as is.", obligatorio=True),
    A("geometry", "orient_as_printed", "bool", False,
      "Rotate the results to the printer frame (Z = build direction) instead of the STL frame.", nivel="advanced"),
    A("geometry", "rotation_z_deg", "float", None,
      "Force the STL to G-code rotation about Z. Empty = detected automatically.",
      unidad="deg", nivel="advanced", nulo=True, minimo=-360, maximo=360),

    # ---------------------------------------------------------------- print (G-code)
    A("print", "gcode", "path", None, "G-code of the same part, as sliced. The material is read from it.",
      obligatorio=True),
    A("print", "infill_pattern", "enum", "auto", "Infill pattern. 'auto' reads it from the G-code.",
      nivel="advanced", opciones=("auto", "grid", "rectilinear", "lines", "gyroid", "honeycomb", "cubic",
                                  "triangles")),
    A("print", "gcode_resolution_mm", "float", 0.2, "Sampling step along each extrusion move.",
      unidad="mm", nivel="advanced", minimo=0.02, maximo=2.0),
    A("print", "material_resolution_mm", "float", 1.0, "Voxel size of the deposited-material map.",
      unidad="mm", nivel="advanced", minimo=0.1, maximo=5.0),
    A("print", "homogenization_scale_mm", "float", 3.0,
      "Averaging length for the deposited material (about one infill cell).",
      unidad="mm", nivel="advanced", minimo=0.2, maximo=20.0),
    A("print", "bridge_skin", "bool", True,
      "Skin printed over a gap (bridging) loses most of its stiffness. Turn off to treat all skin as sound.",
      nivel="advanced"),
    A("print", "bridge_skin_law", "vector3", [0.6, 1.3, 23.0],
      "Bridging law [a0, a1, a_r]: no loss below a half-span a0, full loss above a1; layers above "
      "recover with a_r.", unidad="mm", nivel="advanced"),
    A("print", "treat_as_solid", "bool", False,
      "Ignore the G-code structure and treat the part as fully solid (what a conventional FEA does). "
      "For comparison only.", nivel="advanced"),
    A("print", "infill_stiffness_scale", "float", 1.0,
      "Multiplier on the infill stiffness. For sensitivity studies; leave at 1.", nivel="advanced",
      minimo=0.0, maximo=10.0),

    # ---------------------------------------------------------------- material
    A("material", "name", "text", "pla",
      "Material from the library (MATERIALES/<name>.json) or a path to a material file."),

    # ---------------------------------------------------------------- mesh
    A("mesh", "level", "enum", "normal",
      "Mesh density. 'custom' uses the edge size below.", opciones=("coarse", "normal", "fine", "custom")),
    A("mesh", "element_order", "int", 2,
      "2 = quadratic elements (accurate in bending). 1 = linear (fast preview, too stiff in bending).",
      opciones=(1, 2), nivel="advanced"),
    A("mesh", "surface_edge_mm", "float", None,
      "Target element edge on the surface. Used only with level 'custom'.",
      unidad="mm", nivel="advanced", nulo=True, minimo=0.2, maximo=50.0),
    A("mesh", "max_elements", "int", None,
      "Upper limit on the number of elements, to protect memory. Empty = set by the level.",
      nivel="advanced", nulo=True, minimo=1000, maximo=5_000_000),
    A("mesh", "check_convergence", "bool", False,
      "Repeat the analysis with edges ×1.5 and report how much the result changes.", nivel="advanced"),

    # ---------------------------------------------------------------- solver
    A("solver", "method", "enum", "auto",
      "Linear solver. 'auto' tries iterative (GAMG) first and falls back to others if it does not converge.",
      nivel="advanced", opciones=("auto", "gamg", "hypre", "jacobi", "lu")),
    A("solver", "max_iterations", "int", 1000, "Iteration limit for the iterative solver.",
      nivel="advanced", minimo=10, maximo=100_000),
    A("solver", "direct_dof_limit", "int", 250_000,
      "Largest problem (degrees of freedom) solved with the direct solver; above it, memory runs out.",
      nivel="advanced", minimo=1000, maximo=5_000_000),
    A("solver", "hypre_dof_limit", "int", 300_000,
      "Largest problem for the BoomerAMG fallback.", nivel="advanced", minimo=1000, maximo=5_000_000),
    A("solver", "rigid_body_modes", "bool", True,
      "Give the solver the rigid-body modes (faster, more robust convergence).", nivel="advanced"),
    A("solver", "void_stiffness", "float", 1e-6,
      "Stiffness left in empty cells, as a fraction of solid. Keeps the system solvable.",
      nivel="advanced", minimo=1e-12, maximo=1e-2),
    A("solver", "show_residual", "bool", False, "Print the residual at every iteration.", nivel="advanced"),

    # ---------------------------------------------------------------- results
    A("results", "target_safety_factor", "float", 2.0,
      "Safety factor the part must reach. The verdict compares against it.", minimo=0.1, maximo=100),
    A("results", "pdf_report", "bool", True, "Write a PDF report."),
    A("results", "report_title", "text", "", "Title on the PDF report. Empty = project name.",
      nivel="advanced"),
    A("results", "report_author", "text", "", "Author on the PDF report.", nivel="advanced"),
    A("results", "output_dir", "path", None,
      "Folder for results. Empty = LAMINAX work folder (.trabajo/projects/<name>).",
      nivel="advanced", nulo=True),
]
del A
POR_RUTA = {a.ruta: a for a in AJUSTES}

# mesh.level -> (nivel interno de prepara_pieza.NIVELES_MALLA, tope de elementos)
NIVELES_MALLA = {"coarse": (2, 60_000), "normal": (3, 150_000), "fine": (5, 450_000), "custom": (3, 150_000)}
CARAS = ("X_min", "X_max", "Y_min", "Y_max", "Z_min", "Z_max")
NORMALES = ("+X", "-X", "+Y", "-Y", "+Z", "-Z")
UNIONES = ("ideal", "adhesive", "bolt")
CAMPOS_UNION = {"ideal": (), "adhesive": ("tensile_limit_MPa", "shear_limit_MPa"),
                "bolt": ("bearing_limit_MPa", "shear_limit_N")}


# =============================================================================
# Validación
# =============================================================================
def _es_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _comprobar_valor(a, v, errores):
    if v is None:
        if a.obligatorio:
            errores.append(f"{a.ruta}: required. {a.ayuda}")
        elif not a.nulo and a.defecto is not None:
            errores.append(f"{a.ruta}: cannot be empty")
        return
    if a.tipo in ("float", "int"):
        if not _es_num(v) or (a.tipo == "int" and float(v) != int(v)):
            errores.append(f"{a.ruta}: must be {'a whole number' if a.tipo == 'int' else 'a number'} (got {v!r})")
            return
        if a.opciones and v not in a.opciones:
            errores.append(f"{a.ruta}: must be one of {', '.join(map(str, a.opciones))} (got {v!r})")
        if a.minimo is not None and v < a.minimo:
            errores.append(f"{a.ruta}: must be at least {a.minimo} {a.unidad}".rstrip() + f" (got {v})")
        if a.maximo is not None and v > a.maximo:
            errores.append(f"{a.ruta}: must be at most {a.maximo} {a.unidad}".rstrip() + f" (got {v})")
    elif a.tipo == "bool":
        if not isinstance(v, bool):
            errores.append(f"{a.ruta}: must be true or false (got {v!r})")
    elif a.tipo == "enum":
        if v not in a.opciones:
            errores.append(f"{a.ruta}: must be one of {', '.join(map(str, a.opciones))} (got {v!r})")
    elif a.tipo in ("path", "text"):
        if not isinstance(v, str):
            errores.append(f"{a.ruta}: must be text (got {v!r})")
    elif a.tipo == "vector3":
        if not (isinstance(v, list) and len(v) == 3 and all(_es_num(x) for x in v)):
            errores.append(f"{a.ruta}: must be a list of three numbers (got {v!r})")


def _comprobar_region(r, donde, errores):
    if not isinstance(r, dict):
        errores.append(f"{donde}: must be an object such as {{\"type\": \"faces\", \"triangles\": [...]}}")
        return
    t = r.get("type")
    if t == "faces":
        tri = r.get("triangles")
        if not (isinstance(tri, list) and tri and all(isinstance(i, int) and i >= 0 for i in tri)):
            errores.append(f"{donde}.triangles: must be a non-empty list of STL triangle numbers")
    elif t == "box":
        for k in ("min", "max"):
            v = r.get(k)
            if not (isinstance(v, list) and len(v) == 3 and all(_es_num(x) for x in v)):
                errores.append(f"{donde}.{k}: must be a point [x, y, z] in mm")
    elif t == "cylinder":
        c = r.get("center")
        if not (isinstance(c, list) and len(c) == 3 and all(_es_num(x) for x in c)):
            errores.append(f"{donde}.center: must be a point [x, y, z] in mm")
        if not (_es_num(r.get("radius")) and r["radius"] > 0):
            errores.append(f"{donde}.radius: must be a positive number in mm")
        if str(r.get("axis", "")).upper() not in ("X", "Y", "Z"):
            errores.append(f"{donde}.axis: must be X, Y or Z")
    elif t == "end":
        if r.get("face") not in CARAS:
            errores.append(f"{donde}.face: must be one of {', '.join(CARAS)}")
    else:
        errores.append(f"{donde}.type: must be faces, box, cylinder or end (got {t!r})")
        return
    n = r.get("normal")
    if n is not None and str(n).upper().replace(" ", "") not in NORMALES:
        errores.append(f"{donde}.normal: must be one of {', '.join(NORMALES)}")


def _comprobar_contorno(cc, errores):
    if not isinstance(cc, dict):
        errores.append("boundary_conditions: must be an object with 'supports' and 'loads'")
        return
    sup, car = cc.get("supports", []), cc.get("loads", [])
    for nombre, lista in (("supports", sup), ("loads", car)):
        if not isinstance(lista, list):
            errores.append(f"boundary_conditions.{nombre}: must be a list")
    if not isinstance(sup, list) or not isinstance(car, list):
        return
    if not sup:
        errores.append("boundary_conditions.supports: add at least one support, or the part is free to move")
    vistos = set()
    for nombre, lista in (("supports", sup), ("loads", car)):
        for i, c in enumerate(lista):
            donde = f"boundary_conditions.{nombre}[{i}]"
            if not isinstance(c, dict):
                errores.append(f"{donde}: must be an object")
                continue
            n = c.get("name") or f"{nombre[:-1]} {i + 1}"
            if n in vistos:
                errores.append(f"{donde}.name: '{n}' is used twice")
            vistos.add(n)
            _comprobar_region(c.get("region"), f"{donde}.region", errores)
            if nombre == "loads":
                f = c.get("force_N")
                if not (isinstance(f, list) and len(f) == 3 and all(_es_num(x) for x in f)):
                    errores.append(f"{donde}.force_N: must be a force vector [Fx, Fy, Fz] in N")
                elif not any(f):
                    errores.append(f"{donde}.force_N: the force is zero")
            else:
                u = c.get("joint", {"type": "ideal"})
                if not isinstance(u, dict) or u.get("type", "ideal") not in UNIONES:
                    errores.append(f"{donde}.joint.type: must be one of {', '.join(UNIONES)}")
                    continue
                validos = CAMPOS_UNION[u.get("type", "ideal")]
                for k, v in u.items():
                    if k == "type":
                        continue
                    if k not in validos:
                        errores.append(f"{donde}.joint.{k}: not used by a '{u.get('type', 'ideal')}' joint"
                                       + (f" (valid: {', '.join(validos)})" if validos else ""))
                    elif not (_es_num(v) and v > 0):
                        errores.append(f"{donde}.joint.{k}: must be a positive number")
    t = cc.get("thermal", {})
    if not isinstance(t, dict):
        errores.append("boundary_conditions.thermal: must be an object")
    else:
        if not isinstance(t.get("enabled", False), bool):
            errores.append("boundary_conditions.thermal.enabled: must be true or false")
        if not _es_num(t.get("delta_T_C", -40.0)):
            errores.append("boundary_conditions.thermal.delta_T_C: must be a number in °C")


def validar(proyecto, carpeta=None, comprobar_archivos=True, solo_malla=False):
    """Devuelve el proyecto completo (con los valores por defecto puestos) o lanza ErrorProyecto con
    TODOS los problemas a la vez. `carpeta` es donde está el archivo del proyecto: las rutas relativas
    se resuelven respecto a ella. Con `solo_malla` las condiciones de contorno no se miran (la malla no
    depende de ellas): se puede mallar antes de poner apoyos y cargas, como en cualquier programa de FEA."""
    errores = []
    if not isinstance(proyecto, dict):
        raise ErrorProyecto(["the project file must contain a JSON object"])
    desconocidas = set(proyecto) - set(SECCIONES) - {"laminax", "name"}
    for s in sorted(desconocidas):
        errores.append(f"{s}: unknown section (valid: {', '.join(SECCIONES)})")
    completo = {"laminax": VERSION_FORMATO, "name": proyecto.get("name") or "project"}
    for s in SECCIONES:
        dado = proyecto.get(s, {})
        if not isinstance(dado, dict):
            errores.append(f"{s}: must be an object")
            dado = {}
        if s == "boundary_conditions" and solo_malla:
            completo[s] = {"supports": [], "loads": [], "thermal": {"enabled": False, "delta_T_C": -40.0}}
            continue
        if s == "boundary_conditions":
            _comprobar_contorno(dado, errores)
            completo[s] = {"supports": dado.get("supports", []), "loads": dado.get("loads", []),
                           "thermal": {"enabled": False, "delta_T_C": -40.0, **dado.get("thermal", {})}}
            continue
        propias = {a.clave: a for a in AJUSTES if a.seccion == s}
        for k in sorted(set(dado) - set(propias)):
            errores.append(f"{s}.{k}: unknown setting (valid: {', '.join(propias)})")
        completo[s] = {}
        for k, a in propias.items():
            v = dado.get(k, a.defecto)
            _comprobar_valor(a, v, errores)
            completo[s][k] = v
    m = completo["mesh"]
    if m["level"] == "custom" and m["surface_edge_mm"] is None:
        errores.append("mesh.surface_edge_mm: required when mesh.level is 'custom'")
    if comprobar_archivos and carpeta is not None:
        for r, ext in (("geometry.stl", (".stl",)), ("print.gcode", (".gcode", ".gco", ".g"))):
            s, k = r.split(".")
            v = completo[s][k]
            if isinstance(v, str):
                p = resolver(v, carpeta)
                if not os.path.isfile(p):
                    errores.append(f"{r}: file not found: {p}")
                elif not p.lower().endswith(ext):
                    errores.append(f"{r}: expected a {'/'.join(ext)} file (got {os.path.basename(p)})")
        if ruta_material(completo["material"]["name"], carpeta) is None:
            errores.append(f"material.name: no material called '{completo['material']['name']}' "
                           f"(available: {', '.join(materiales_disponibles())})")
    if errores:
        raise ErrorProyecto(errores)
    return completo


def resolver(ruta, carpeta):
    ruta = os.path.expanduser(ruta)
    return ruta if os.path.isabs(ruta) else os.path.normpath(os.path.join(carpeta, ruta))


def materiales_disponibles():
    d = os.path.join(AQUI, "MATERIALES")
    return sorted(f[:-5] for f in os.listdir(d) if f.endswith(".json") and f != "celdas_relleno.json")


def ruta_material(nombre, carpeta):
    if nombre.endswith(".json"):
        p = resolver(nombre, carpeta)
        return p if os.path.isfile(p) else None
    p = os.path.join(AQUI, "MATERIALES", nombre + ".json")
    return p if nombre in materiales_disponibles() else None


def cargar(ruta_proyecto, comprobar_archivos=True, solo_malla=False):
    """Lee y valida un archivo .laminax.json. Errores de JSON incluidos, con línea y columna."""
    try:
        with open(ruta_proyecto, encoding="utf-8") as f:
            datos = json.load(f)
    except FileNotFoundError:
        raise ErrorProyecto([f"project file not found: {ruta_proyecto}"])
    except json.JSONDecodeError as e:
        raise ErrorProyecto([f"{os.path.basename(ruta_proyecto)} is not valid JSON: {e.msg} "
                             f"(line {e.lineno}, column {e.colno})"])
    return validar(datos, os.path.dirname(os.path.abspath(ruta_proyecto)), comprobar_archivos, solo_malla)


# =============================================================================
# Traducción a la configuración interna del motor
# =============================================================================
def _region_motor(r):
    t = r["type"]
    if t == "faces":
        d = {"tipo": "region", "triangulos": list(r["triangles"])}
    elif t == "box":
        lo, hi = r["min"], r["max"]
        d = {"tipo": "caja", "coords": [lo[0], hi[0], lo[1], hi[1], lo[2], hi[2]]}
    elif t == "cylinder":
        d = {"tipo": "cilindro", "centro": list(r["center"]), "radio": r["radius"], "eje": r["axis"].upper()}
    else:
        d = {"tipo": "end", "cara": r["face"]}
    if r.get("normal"):
        d["normal"] = r["normal"]
    return d


def _union_motor(u):
    u = dict(u or {"type": "ideal"})
    d = {"tipo": u.pop("type", "ideal")}
    nombres = {"tensile_limit_MPa": "limite_traccion_MPa", "shear_limit_MPa": "limite_cortante_MPa",
               "bearing_limit_MPa": "limite_aplastamiento_MPa", "shear_limit_N": "limite_cortante_N"}
    for k, v in u.items():
        d[nombres.get(k, k)] = v
    return d


def a_config_motor(p, carpeta_proyecto, carpeta_salida):
    """Proyecto validado -> dict de configuración interna (el config.json de siempre del motor)."""
    g, pr, m, s, r, cc = (p["geometry"], p["print"], p["mesh"], p["solver"], p["results"],
                          p["boundary_conditions"])
    nivel, tope = NIVELES_MALLA[m["level"]]
    malla = {"orden_elemento": m["element_order"], "nivel_malla": nivel,
             "presupuesto_tets": m["max_elements"] or tope,
             "orientar_como_impresion": g["orient_as_printed"],
             "res_gcode_mm": pr["gcode_resolution_mm"], "res_material_mm": pr["material_resolution_mm"],
             "escala_homogenizacion_mm": pr["homogenization_scale_mm"]}
    if m["level"] == "custom":
        malla["objetivo_malla_mm"] = m["surface_edge_mm"]
    if g["rotation_z_deg"] is not None:
        malla["rotacion_z_deg"] = g["rotation_z_deg"]
    sal = lambda n: os.path.join(carpeta_salida, n)
    a0, a1, ar = pr["bridge_skin_law"]
    return {
        "archivos": {"input_stl": resolver(g["stl"], carpeta_proyecto),
                     "input_gcode": resolver(pr["gcode"], carpeta_proyecto),
                     "output_report": sal("reporte_resultados.json"),
                     "output_xdmf": sal("resultados_mecanicos.xdmf"), "output_pdf": sal("informe.pdf")},
        "informe": {"proyecto": r["report_title"] or p["name"], "ingeniero": r["report_author"],
                    "fos_objetivo": r["target_safety_factor"], "pdf": r["pdf_report"]},
        "malla": malla,
        "condiciones_impresion": {"patron_infill": "" if pr["infill_pattern"] == "auto" else pr["infill_pattern"]},
        "condiciones_contorno": {
            "anclajes": [{"nombre": c.get("name") or f"support {i + 1}", **_region_motor(c["region"]),
                          "union": _union_motor(c.get("joint"))} for i, c in enumerate(cc["supports"])],
            "fuerzas": [{"nombre": c.get("name") or f"load {i + 1}", **_region_motor(c["region"]),
                         "vector_N": [float(x) for x in c["force_N"]]} for i, c in enumerate(cc["loads"])]},
        "carga_termica": {"activar": cc["thermal"]["enabled"], "delta_T_Celsius": cc["thermal"]["delta_T_C"]},
        "avanzado": {
            "macizo": pr["treat_as_solid"], "escala_relleno": pr["infill_stiffness_scale"],
            "ley_puentes": [a0, a1, ar] if pr["bridge_skin"] else None,
            "precondicionador": "gamg" if s["method"] == "auto" else s["method"],
            "max_iteraciones": s["max_iterations"], "limite_gdl_lu": s["direct_dof_limit"],
            "limite_gdl_hypre": s["hypre_dof_limit"], "espacio_nulo": s["rigid_body_modes"],
            "rigidez_minima": s["void_stiffness"], "monitor_ksp": s["show_residual"]},
    }


# =============================================================================
# Lectura de los ajustes avanzados desde el motor (sustituye a os.environ)
# =============================================================================
_ENTORNO = {   # clave interna -> (variable de entorno antigua, conversión)
    "macizo": ("LAMINAX_FORCE_SOLID", lambda v: v == "1"),
    "escala_relleno": ("LAMINAX_INFILL_SCALE", float),
    "ley_puentes": ("LAMINAX_PUENTES", lambda v: None if v.strip() == "0"
                    else [float(x) for x in v.split(",")]),
    "precondicionador": ("LAMINAX_PC", str),
    "max_iteraciones": ("LAMINAX_MAXIT", int),
    "limite_gdl_lu": ("LAMINAX_LU_DOF_LIMIT", int),
    "limite_gdl_hypre": ("LAMINAX_HYPRE_DOF_LIMIT", int),
    "espacio_nulo": ("LAMINAX_NULLSPACE", lambda v: v == "1"),
    "rigidez_minima": ("LAMINAX_RIGIDEZ_MINIMA", float),
    "monitor_ksp": ("LAMINAX_KSP_MONITOR", lambda v: v == "1"),
}
_DEFECTOS_AVANZADO = {
    "macizo": False, "escala_relleno": 1.0, "ley_puentes": [0.6, 1.3, 23.0], "precondicionador": "gamg",
    "max_iteraciones": 1000, "limite_gdl_lu": 250_000, "limite_gdl_hypre": 300_000, "espacio_nulo": True,
    "rigidez_minima": 1e-6, "monitor_ksp": False,
}


def avanzado(config, clave):
    """Valor de un ajuste avanzado para el motor. Orden: variable de entorno LAMINAX_* (solo desarrollo)
    > sección `avanzado` de la configuración > valor por defecto."""
    var, conv = _ENTORNO[clave]
    if os.environ.get(var, "").strip():
        return conv(os.environ[var])
    return (config or {}).get("avanzado", {}).get(clave, _DEFECTOS_AVANZADO[clave])


# =============================================================================
# Plantilla y referencia
# =============================================================================
def plantilla(nombre="my_part", stl="part.stl", gcode="part.gcode"):
    """Proyecto mínimo: solo lo básico. Lo demás toma su valor por defecto."""
    return {"laminax": VERSION_FORMATO, "name": nombre,
            "geometry": {"stl": stl}, "print": {"gcode": gcode}, "material": {"name": "pla"},
            "mesh": {"level": "normal"},
            "boundary_conditions": {
                "supports": [{"name": "fixed end", "region": {"type": "end", "face": "X_min"}}],
                "loads": [{"name": "tip load", "region": {"type": "end", "face": "X_max"},
                           "force_N": [0.0, 0.0, -100.0]}]},
            "results": {"target_safety_factor": 2.0}}


def referencia_markdown():
    """Tabla de todos los ajustes, para la documentación."""
    filas = ["| Setting | Level | Type | Default | Unit | Description |", "|---|---|---|---|---|---|"]
    for a in AJUSTES:
        tipo = a.tipo + (f" ({' / '.join(map(str, a.opciones))})" if a.opciones else "")
        defecto = "required" if a.obligatorio else ("auto" if a.defecto is None else json.dumps(a.defecto))
        filas.append(f"| `{a.ruta}` | {a.nivel} | {tipo} | {defecto} | {a.unidad} | {a.ayuda} |")
    return "\n".join(filas)
