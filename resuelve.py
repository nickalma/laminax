import numpy as np
import sys
import argparse
import json
import os
import time
import hashlib

# Versión del motor: se estampa en cada reporte para trazabilidad (¿con qué versión se
# generó este informe? ¿con qué ficheros exactos?). Subirla en cada release relevante.
from version import VERSION as LAMINAX_VERSION
import rutas  # noqa: F401  (carpeta de trabajo y caché JIT, antes que dolfinx)
from mpi4py import MPI
import ufl
from dolfinx import mesh, fem, io, default_scalar_type
from petsc4py import PETSc
from scipy.spatial import cKDTree

# Núcleo físico-constitutivo (en constitutivo.py, verificable de forma aislada)
from constitutivo import (calcular_Cij, rotar_matriz_C, calcular_esfuerzo, escalar_rigidez,
                          matriz_6x6)
from relleno import densidad_macizo, factores, normalizar_patron
from cache_caso import dir_cache, huella_caso, tocar
from fallo import fos_de_pieza
from regiones import MarcoSTL, en_region
from ajustes import avanzado

# =============================================================================
# BLINDAJE 1: IMPRESIÓN SEGURA MPI (Solo el procesador maestro habla)
# =============================================================================
def print0(*args, **kwargs):
    if MPI.COMM_WORLD.rank == 0:
        print(*args, **kwargs)

# =============================================================================
# BLINDAJE 2: INTERFAZ DE LÍNEA DE COMANDOS (CLI)
# =============================================================================
parser = argparse.ArgumentParser(description="Laminax Solver - Motor de Elementos Finitos")
parser.add_argument("--config", type=str, required=True, help="Engine configuration (JSON)")
parser.add_argument("--mat", type=str, required=True, help="Material file (JSON)")
args = parser.parse_args()

# =============================================================================
# BLINDAJE 3: LECTURA Y VALIDACIÓN ESTRICTA (Fail-Fast)
# =============================================================================
print0("0. Checking the configuration and material files...")

def load_json_safe(filepath):
    try:
        with open(filepath, "r") as file:
            return json.load(file)
    except FileNotFoundError:
        print0(f"✗ File not found: '{filepath}'.")
        sys.exit(1)
    except json.JSONDecodeError as e:
        print0(f"✗ The file '{filepath}' is not valid JSON. Details: {e}")
        sys.exit(1)

config = load_json_safe(args.config)
material_properties = load_json_safe(args.mat)

# Resistencia y calibración: frente a ensayos de dos laboratorios (VALIDATION.md)
# la rigidez sale a ±8 % con el material de literatura, pero la carga de rotura entre el 48 % y el
# 120 % de la medida: depende del filamento y de la impresora concretos. calibrar.py marca el suyo.
material_calibrado = material_properties.get("_procedencia", {}).get("metodo") == "calibrado"
AVISO_SIN_CALIBRAR = (
    "WARNING (UNCALIBRATED MATERIAL): the strengths come from the literature, not from the filament and "
    "printer used. Against published tests, stiffness comes out within ±8 %, but the failure load between "
    "48 % and 120 % of the measured one: the FoS is indicative and may be up to 20 % optimistic. To use "
    "the FoS as a design value, calibrate the material with 3-5 coupons (calibrar.py).")

# Validamos que las claves maestras existan antes de arrancar
claves_config = ["archivos", "malla", "condiciones_contorno"]
for clave in claves_config:
    if clave not in config:
        print0(f"✗ Required section '{clave}' is missing in {args.config}.")
        sys.exit(1)

claves_mat = ["material_filamento", "resistencias_rotura_MPa"]
for clave in claves_mat:
    if clave not in material_properties:
        print0(f"✗ Required section '{clave}' is missing in {args.mat}.")
        sys.exit(1)

# Tamaño de elemento (lo escribe prepara_pieza en el caché). Solo se usa como TOLERANCIA
# para localizar las caras de apoyos/fuerzas. No es un parámetro del config (se deriva).
_cache = dir_cache(config)
if not os.path.exists(os.path.join(_cache, "funciones_datos.npz")):
    print0(f"✗ This case is not prepared (or the STL, G-code or mesh changed). "
           f"Run first:\n   python prepara_pieza.py --config {args.config}")
    sys.exit(1)
tocar(_cache)
_datos_meta = np.load(os.path.join(_cache, "funciones_datos.npz"))
if "voxel_size_usado" not in _datos_meta.files:
    print0("✗ The cache has no element size. Run prepara_pieza.py again.")
    sys.exit(1)
voxel_size = float(_datos_meta["voxel_size_usado"])
# El caché es único: comprobar que es de ESTE caso y no del último que se preparó.
_huella_cache = str(_datos_meta["huella_caso"]) if "huella_caso" in _datos_meta.files else None
if _huella_cache != huella_caso(config):
    print0(f"✗ The cache does not match {args.config} (another case was prepared, or "
           f"the STL, G-code or mesh changed). Run first:\n"
           f"   python prepara_pieza.py --config {args.config}")
    sys.exit(1)
os.makedirs(os.path.dirname(config["archivos"]["output_xdmf"]), exist_ok=True)

# =============================================================================
# 1. CARGA DE GEOMETRÍA DESDE EL CACHÉ (MODO RELÁMPAGO Y SEGURO)
# =============================================================================
print0("1. Loading the prepared mesh from the cache...")

cache_path = os.path.join(_cache, "geometria_laminada.xdmf")
cache_datos_path = os.path.join(_cache, "funciones_datos.npz")

if not os.path.exists(cache_path) or not os.path.exists(cache_datos_path):
    print0("✗ There is no prepared mesh. Run prepara_pieza.py first.")
    sys.exit(1)

try:
    with io.XDMFFile(MPI.COMM_WORLD, cache_path, "r") as xdmf:
        domain = xdmf.read_mesh(name="mesh")
except Exception as e:
    print0(f"✗ The cached XDMF mesh is corrupt. Prepare the part again. Details: {e}")
    sys.exit(1)

W_escalar = fem.functionspace(domain, ("DG", 0))

vf_wall = fem.Function(W_escalar, name="vf_wall")
vf_skin = fem.Function(W_escalar, name="vf_skin")
vf_infill = fem.Function(W_escalar, name="vf_infill")
theta_func = fem.Function(W_escalar, name="theta_func")
theta_func_b = fem.Function(W_escalar, name="theta_func_b")
calidad_piel = fem.Function(W_escalar, name="calidad_piel")   # 1 = piel buena; < 1 = impresa en puente
calidad_piel.x.array[:] = 1.0

try:
    datos = np.load(cache_datos_path)
    old_coords = datos["coords"]
    new_coords = W_escalar.tabulate_dof_coordinates()
    
    print0("   -> Mapping the material onto the mesh (cKDTree)...")
    tree = cKDTree(old_coords)
    # Buscamos para cada nueva coordenada, su índice exacto en las coordenadas antiguas
    _, mapeo_indices = tree.query(new_coords)

    vf_wall.x.array[:] = datos["vf_wall"][mapeo_indices]
    vf_skin.x.array[:] = datos["vf_skin"][mapeo_indices]
    vf_infill.x.array[:] = datos["vf_infill"][mapeo_indices]
    theta_func.x.array[:] = datos["theta_func"][mapeo_indices]
    if "calidad_piel" in datos.files:
        calidad_piel.x.array[:] = datos["calidad_piel"][mapeo_indices]
    if "theta_func_b" in datos.files:
        theta_func_b.x.array[:] = datos["theta_func_b"][mapeo_indices]
    else:   # caché de antes del laminado: una sola dirección
        theta_func_b.x.array[:] = theta_func.x.array
        print0("   ⚠ Cache from an older version (no second bead layer): prepare the part again.")

    # DIAGNÓSTICO: forzar material macizo (vf=1) para aislar el efecto del campo vf
    # del efecto de la geometría voxelizada (staircase) en estudios de convergencia.
    _macizo = avanzado(config, "macizo")
    if _macizo:
        vf_wall.x.array[:] = 1.0
        vf_skin.x.array[:] = 0.0
        vf_infill.x.array[:] = 0.0
        print0("   ⚠ Part treated as SOLID (print.treat_as_solid): the G-code structure is ignored.")

    # Referencia de macizo: lo impreso macizo de este G-code equivale al material de pla.json
    # (probetas impresas al 100 %). Pared y piel se escalan a esa lectura; el relleno la usa como
    # extremo de su ley (relleno.factores). Ver relleno.densidad_macizo.
    rho_macizo = 1.0
    if not _macizo:
        rho_macizo = densidad_macizo(vf_wall.x.array, vf_skin.x.array, vf_infill.x.array)
        _sol = vf_wall.x.array + vf_skin.x.array
        _f = np.minimum(1.0 / rho_macizo, 1.0 / np.maximum(_sol, 1e-12))   # pared+piel nunca > 1
        vf_wall.x.array[:] *= _f
        vf_skin.x.array[:] *= _f
        vf_infill.x.array[:] = np.minimum(vf_infill.x.array, 1.0 - (vf_wall.x.array + vf_skin.x.array))
        print0(f"   -> Solid reference: this G-code deposits {100 * rho_macizo:.1f} % in walls and skins; "
               f"that equals the reference material")

    # OPTIMIZACIÓN: escalar la DENSIDAD DE RELLENO sin re-laminar. optimizar.py barre este
    # factor (misma malla/material cacheados) para hallar el relleno mínimo que cumple el FoS.
    # Al escalar vf_infill, la homogeneización Gibson-Ashby recalcula la rigidez sola. Default
    # 1.0 = sin efecto (cero impacto en un análisis normal). Se acota a [0,1] (fracción física).
    _infill_scale = float(avanzado(config, "escala_relleno"))
    if abs(_infill_scale - 1.0) > 1e-9:
        vf_infill.x.array[:] = np.clip(vf_infill.x.array * _infill_scale, 0.0, 1.0)
        print0(f"   -> Infill stiffness scaled ×{_infill_scale:.3f} (print.infill_stiffness_scale)")

    vf_wall.x.scatter_forward()
    vf_skin.x.scatter_forward()
    vf_infill.x.scatter_forward()
    theta_func.x.scatter_forward()
    theta_func_b.x.scatter_forward()
except Exception as e:
    print0(f"✗ Could not map the material onto the mesh. Details: {e}")
    sys.exit(1)

print0(f"   -> Cache loaded: {domain.topology.index_map(3).size_local} 3D elements.")

# AVISO de alineación floja: si el STL y el G-code no casaron bien en el PASO 1, el material
# está mal mapeado y los resultados no son fiables. resuelve.py no debe callárselo.
try:
    _err_align = float(datos["align_err_mm"]) if "align_err_mm" in datos.files else 0.0
    if _err_align > 2.0:
        print0(f"⚠ WARNING: poor STL↔G-code alignment ({_err_align:.2f} mm). The material may be "
               f"mapped wrongly and the results may not be reliable. Check that the STL and G-code are "
               f"the SAME part (geometry and scale).")
except Exception:
    pass
# =============================================================================
# 2. PROPIEDADES ORTÓTROPAS (Material Único)
#    calcular_Cij vive ahora en laminax_core.py (importado arriba)
# =============================================================================
# Leemos las propiedades puras del filamento
mf = material_properties["material_filamento"]
C_filamento = calcular_Cij(
    E1=mf["E_xyz"][0], E2=mf["E_xyz"][1], E3=mf["E_xyz"][2],
    nu12=mf["nu_xyz"][0], nu13=mf["nu_xyz"][1], nu23=mf["nu_xyz"][2],
    G12=mf["G_xyz"][0], G13=mf["G_xyz"][1], G23=mf["G_xyz"][2]
)

if np.linalg.eigvalsh(matriz_6x6(C_filamento)).min() <= 0:
    print0(f"✗ The constants in {args.mat} are not physically admissible "
           f"(stiffness matrix not positive definite). Check E, nu and G.")
    sys.exit(1)


# =============================================================================
# 3. HOMOGENEIZACIÓN CONTINUA (Modelo Topológico de Gibson-Ashby)
# =============================================================================
# =============================================================================
# 3. HOMOGENEIZACIÓN CONTINUA (Leyes de Potencia Calibrables por Patrón)
# =============================================================================
print0("3. Building the effective material model...")

# 1. Fracciones topológicas seguras
vf_solido = ufl.conditional(vf_wall + vf_skin > 1.0, 1.0, vf_wall + vf_skin)
vf_celular = ufl.conditional(vf_infill < 0.0, 0.0, vf_infill) 
vf_total = ufl.conditional(vf_solido + vf_celular > 1.0, 1.0, vf_solido + vf_celular)

# 2. Patrón: el del G-code manda; el del config solo se usa si el G-code no lo declara.
_patron_gcode = str(_datos_meta["patron_gcode"]) if "patron_gcode" in _datos_meta.files else ""
_patron_deducido = str(_datos_meta["patron_deducido"]) if "patron_deducido" in _datos_meta.files else ""
_patron_config = config.get("condiciones_impresion", {}).get("patron_infill", "")
# Orden: lo que declara el G-code; si no, lo deducido de sus trayectorias; si no, el config.
patron_usuario = _patron_gcode or _patron_deducido or _patron_config or "grid"
patron_fuente = ("G-code" if _patron_gcode else "inferred from the toolpaths" if _patron_deducido
                 else "config" if _patron_config else "default")
celda_relleno, _celda_exacta = normalizar_patron(patron_usuario)
if celda_relleno is None:
    avisos_patron = (f"The pattern '{patron_usuario}' has no computed law: rectilinear is used.")
    celda_relleno = "rectilinear"
elif not _celda_exacta:
    avisos_patron = (f"The pattern '{patron_usuario}' has no law of its own: the closest one, '{celda_relleno}', "
                     f"is used. The infill stiffness is approximate.")
elif patron_fuente == "inferred from the toolpaths":
    avisos_patron = (f"The G-code does not declare its infill pattern: from its toolpaths it is '{patron_usuario}'.")
elif patron_fuente != "G-code":
    avisos_patron = (f"The G-code does not declare its infill pattern: '{patron_usuario}' is used ({patron_fuente}).")
else:
    avisos_patron = None
if avisos_patron:
    print0(f"⚠️  {avisos_patron}")
theta_relleno_rad = float(_datos_meta["theta_relleno"]) if "theta_relleno" in _datos_meta.files else 0.0
print0(f"   -> Infill: {patron_usuario} ({patron_fuente}), cell '{celda_relleno}', "
       f"angle {np.degrees(theta_relleno_rad):.0f}°")

# 3. Mezcla de fases: fase maciza (pared+piel) + fase de relleno a la densidad de ESA fase.
_phi_s = np.clip(vf_wall.x.array + vf_skin.x.array, 0.0, 1.0)
_phi_c = 1.0 - _phi_s
_rho = np.clip(vf_infill.x.array / np.maximum(_phi_c, 1e-6), 0.0, 1.0)
_fac = factores(celda_relleno, _rho, rho_macizo)

def _campo_dg0(valores, nombre):
    f = fem.Function(W_escalar, name=nombre)
    f.x.array[:] = np.maximum(valores, 1e-9)
    return f

f_xy, f_z = _campo_dg0(_fac["E_xy"], "f_xy"), _campo_dg0(_fac["E_z"], "f_z")
f_sh, f_sxy = _campo_dg0(_fac["G_z"], "f_sh"), _campo_dg0(_fac["G_xy"], "f_sxy")
S_xy, S_z = _campo_dg0(_fac["S_xy"], "S_xy"), _campo_dg0(_fac["S_z"], "S_z")
S_sh, S_sxy = _campo_dg0(_fac["S_sh"], "S_sh"), _campo_dg0(_fac["S_sxy"], "S_sxy")
theta_relleno = fem.Constant(domain, default_scalar_type(theta_relleno_rad))

# Pared y piel siguen la dirección del cordón; el relleno, los ejes de su celda.
# Pared y piel: media de las dos capas de cordón (laminado; ver material.capas_cordon). Una pared
# tiene las dos iguales; una piel alterna, +45° y -45°, y así no aparece el acoplamiento C16 falso.
_C_a, _C_b = rotar_matriz_C(C_filamento, theta_func), rotar_matriz_C(C_filamento, theta_func_b)
C_solido_rot = {k: 0.5 * (_C_a[k] + _C_b[k]) for k in _C_a}
C_relleno_rot = rotar_matriz_C(escalar_rigidez(C_filamento, f_xy, f_z, f_sh, ufl.sqrt, f_sxy), theta_relleno)
RIGIDEZ_MINIMA = float(avanzado(config, "rigidez_minima"))   # suelo en los huecos (solver.void_stiffness)
# La piel impresa en puente ocupa su sitio pero no trabaja: su parte de la fase maciza no aporta
# rigidez (material._perdida_por_puentes).
vf_solido_util = vf_solido * (vf_wall + calidad_piel * vf_skin) / (vf_wall + vf_skin + 1e-9)
C_eff_rotada = {k: vf_solido_util * C_solido_rot[k] + (1.0 - vf_solido) * C_relleno_rot[k]
                + RIGIDEZ_MINIMA * C_solido_rot[k] for k in C_solido_rot}

def sigma_efectivo(u):
    """Calcula el esfuerzo mecánico a partir del desplazamiento."""
    return calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_eff_rotada)

# =============================================================================
# 4. CONDICIONES DE CONTORNO INTELIGENTES (Cajas/Cilindros y Newtons -> MPa)
# =============================================================================
print("4. Applying the boundary conditions...")
dim = domain.topology.dim
# Orden del elemento. Orden 2 (cuadrático) evita el shear locking del hexaedro
# lineal: en flexión, orden 1 puede sobreestimar la rigidez un 15-60% según la
# malla (ver verificacion/comparativa_locking.py). Orden 2 da ~1% de error con
# muchas menos incógnitas que refinar. Configurable: baja a 1 para previsualizar.
orden_elemento = int(config.get("malla", {}).get("orden_elemento", 2))
print0(f"   -> Element order: {orden_elemento} "
       f"({'quadratic, no locking' if orden_elemento >= 2 else 'linear, fast'})")
V = fem.functionspace(domain, ("Lagrange", orden_elemento, (dim,)))
fdim = dim - 1

bcs = []
facet_indices = []
facet_markers = []
marker_id = 1
fuerzas_aplicadas = {}
avisos_preproceso = []   # se vuelcan al reporte["alertas"] al final (para checklist.py)

coords = domain.geometry.x
# Las regiones (caja, cilindro, extremo, normal) y las fuerzas se dan en el marco del STL, el que
# enseña la interfaz. La malla puede estar girada a la orientación de impresión y escalada a la
# impresa: se evalúa todo en el marco del STL y las fuerzas se giran al de la malla.
_marco_cc = MarcoSTL(_datos_meta)
_coords_stl = _marco_cc.puntos(coords)
limites = {
    "X_min": np.min(_coords_stl[:, 0]), "X_max": np.max(_coords_stl[:, 0]),
    "Y_min": np.min(_coords_stl[:, 1]), "Y_max": np.max(_coords_stl[:, 1]),
    "Z_min": np.min(_coords_stl[:, 2]), "Z_max": np.max(_coords_stl[:, 2])
}

# -----------------------------------------------------------------------------
# Motor de Localización Espacial (Cajas y Cilindros)
# -----------------------------------------------------------------------------
_DIRS_NORMAL = {
    "+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0),
    "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0),
    "+Z": (0.0, 0.0, 1.0), "-Z": (0.0, 0.0, -1.0),
}

def _normales_salientes(facets):
    """Normal unitaria SALIENTE (hacia fuera de la pieza) de cada faceta de frontera.
    Geométrica y exacta para mallas tetraédricas afines. Se usa para quedarse solo
    con la cara física que el usuario quiere (p.ej. el suelo de la cuna = mira a +Y)
    en vez de toda faceta que caiga dentro de una caja 3D (que mezcla suelo y paredes)."""
    tdim = domain.topology.dim
    domain.topology.create_connectivity(fdim, tdim)
    domain.topology.create_connectivity(fdim, 0)
    f2c = domain.topology.connectivity(fdim, tdim)
    f2v = domain.topology.connectivity(fdim, 0)
    # Coordenadas de vértices y centroides vía midpoints (vértice 0-dim => su propia coord)
    fmid = mesh.compute_midpoints(domain, fdim, facets)
    celdas = np.array([f2c.links(f)[0] for f in facets], dtype=np.int32)
    cmid = mesh.compute_midpoints(domain, tdim, celdas)
    todos_v = np.unique(np.concatenate([f2v.links(f) for f in facets]))
    coord_v = mesh.compute_midpoints(domain, 0, todos_v)
    pos = {int(v): coord_v[i] for i, v in enumerate(todos_v)}
    N = np.zeros((len(facets), 3))
    for i, f in enumerate(facets):
        v = f2v.links(f)
        a, b, c = pos[int(v[0])], pos[int(v[1])], pos[int(v[2])]
        n = np.cross(b - a, c - a)
        nn = np.linalg.norm(n)
        if nn < 1e-14:
            continue
        n = n / nn
        if np.dot(n, fmid[i] - cmid[i]) < 0:   # orientar hacia fuera de la celda
            n = -n
        N[i] = n
    return N

def localizar_caras(condicion):
    if condicion["tipo"] == "region":
        # Triángulos del STL elegidos en la interfaz (ver regiones.py)
        frontera = np.sort(mesh.locate_entities_boundary(domain, fdim, lambda x: np.ones(x.shape[1], dtype=bool)))
        dentro = en_region(condicion["triangulos"], config["archivos"]["input_stl"], MarcoSTL(_datos_meta),
                           mesh.compute_midpoints(domain, fdim, frontera), _normales_salientes(frontera))
        return frontera[dentro]
    if condicion["tipo"] == "caja":
        # coords = dos esquinas opuestas; robusto al orden (da igual cuál pongas primero)
        b = condicion["coords"]
        xlo, xhi = min(b[0], b[1]), max(b[0], b[1])
        ylo, yhi = min(b[2], b[3]), max(b[2], b[3])
        zlo, zhi = min(b[4], b[5]), max(b[4], b[5])
        def locator(x):
            return (x[0] >= xlo) & (x[0] <= xhi) & \
                   (x[1] >= ylo) & (x[1] <= yhi) & \
                   (x[2] >= zlo) & (x[2] <= zhi)
                   
    elif condicion["tipo"] == "cilindro":
        cx, cy, cz = condicion["centro"]
        r = condicion["radio"]
        eje = condicion["eje"].upper()
        tol = voxel_size * 0.75 / _marco_cc.escala
        def locator(x):
            if eje == "Z":   d2 = (x[0] - cx)**2 + (x[1] - cy)**2
            elif eje == "Y": d2 = (x[0] - cx)**2 + (x[2] - cz)**2
            else:            d2 = (x[1] - cy)**2 + (x[2] - cz)**2 
            return (d2 >= (r - tol)**2) & (d2 <= (r + tol)**2)
            
    elif condicion["tipo"] == "end":
        cara = condicion["cara"]
        # Tolerancia = MEDIO elemento. Una cara puede no quedar perfectamente plana (p.ej. tras
        # re-orientar un STL girado queda inclinada ~décimas de grado): con una tolerancia muy
        # estrecha solo se cogía media cara. Medio elemento (<1 elemento) abarca la cara entera
        # SIN llegar a la siguiente capa de nodos (que está a ~1 elemento), así que no sobre-coge.
        tol = voxel_size * 0.5 / _marco_cc.escala
        def locator(x):
            eje = 0 if "X" in cara else (1 if "Y" in cara else 2)
            return np.isclose(x[eje], limites[cara], atol=tol)
            
    else:
        raise ValueError(f"Unknown boundary region type: {condicion['tipo']}")
    
    _en_stl = locator
    facets = mesh.locate_entities_boundary(domain, fdim, lambda x: _en_stl(_marco_cc.puntos(x.T).T))
    facets = np.sort(facets)

    # Filtro por orientación de la normal: se queda SOLO con la cara que mira hacia
    # la dirección pedida (p.ej. "+Y" = suelo de la cuna). Hace que la superficie
    # cargada sea LA MISMA en cualquier malla -> la solución converge.
    nrm = condicion.get("normal")
    if nrm and len(facets) > 0:
        clave = nrm.strip().upper().replace(" ", "")
        if clave not in _DIRS_NORMAL:
            raise ValueError(f"Unknown 'normal': {nrm}. Use one of {list(_DIRS_NORMAL)}.")
        d = np.array(_DIRS_NORMAL[clave])
        N = _marco_cc.direcciones(_normales_salientes(facets))
        cos = N @ d
        facets = facets[cos > 0.5]   # dentro de ~60° de la dirección pedida
    return np.sort(facets)

# -----------------------------------------------------------------------------
# 4.1 y 4.2. PROCESAR ANCLAJES Y FUERZAS EN UN SISTEMA UNIFICADO
# -----------------------------------------------------------------------------
anclajes_aplicados = {}
fuerzas_aplicadas = {}

if "anclajes" in config.get("condiciones_contorno", {}):
    for anclaje in config["condiciones_contorno"]["anclajes"]:
        facets = localizar_caras(anclaje)
        if len(facets) > 0:
            dofs = fem.locate_dofs_topological(V, fdim, facets)
            u_zero = np.array([0.0, 0.0, 0.0], dtype=default_scalar_type)
            bcs.append(fem.dirichletbc(u_zero, dofs, V))
            
            facet_indices.append(facets)
            facet_markers.append(np.full_like(facets, marker_id, dtype=np.int32))
            anclajes_aplicados[marker_id] = {
                "nombre": anclaje["nombre"],
                "union": anclaje.get("union", {"tipo": "ideal"}),
                "tipo": anclaje.get("tipo"), "cara": anclaje.get("cara"),   # geometría para la figura
                "triangulos": anclaje.get("triangulos"),
                "coords": anclaje.get("coords"), "radio": anclaje.get("radio"),
                "facets": facets  # <--- NUEVO: Guardamos la geometría para el residual
            }
            marker_id += 1
            print(f"   -> Support '{anclaje['nombre']}' fixed (ID {marker_id-1}).")
        else:
            print(f"⚠ WARNING: the support '{anclaje['nombre']}' caught no mesh face. Check its region.")

if "fuerzas" in config.get("condiciones_contorno", {}):
    for fuerza in config["condiciones_contorno"]["fuerzas"]:
        facets = localizar_caras(fuerza)
        if len(facets) > 0:
            # GUARDIA ANTI-CARGA-MAL-DEFINIDA: si la caja coge varias superficies a la vez
            # (normales muy dispersas) y NO se ha fijado 'normal', la carga depende de la
            # malla y NO converge (fue el bug del hanger). Avisar y sugerir la solución.
            if fuerza.get("tipo") == "caja" and not fuerza.get("normal"):
                N = _normales_salientes(facets)
                coherencia = float(np.linalg.norm(N.mean(axis=0)))   # 1=una cara, ~0=mezcla
                if coherencia < 0.7:
                    ejes = ["+X", "+Y", "+Z", "-X", "-Y", "-Z"]
                    mn = N.mean(axis=0)
                    sug = ejes[int(np.argmax(np.abs(mn)))] if mn[int(np.argmax(np.abs(mn)))] > 0 \
                          else ejes[3 + int(np.argmax(np.abs(mn)))]
                    msg = (f"POORLY DEFINED LOAD: the load '{fuerza['nombre']}' (box) catches SEVERAL "
                           f"surfaces facing different ways (coherence {coherencia:.2f}). "
                           f"The result may NOT converge with the mesh. Add \"normal\": \"{sug}\" "
                           f"(or the right face) to load ONE surface only.")
                    print(f"⚠ WARNING: {msg}")
                    avisos_preproceso.append(msg)
            facet_indices.append(facets)
            facet_markers.append(np.full_like(facets, marker_id, dtype=np.int32))
            fuerzas_aplicadas[marker_id] = {
                "nombre": fuerza["nombre"],
                "vector_N": fuerza["vector_N"],
                "tipo": fuerza.get("tipo"), "cara": fuerza.get("cara"),   # geometría para la figura
                "triangulos": fuerza.get("triangulos"),
                "coords": fuerza.get("coords"), "normal": fuerza.get("normal"),
                "facets": facets
            }
            marker_id += 1
        else:
            print(f"⚠ WARNING: the load '{fuerza['nombre']}' caught no mesh face. "
                  f"Check its region against the part's bounding box.")

# 4.3. Crear Medida de Integración (ds) para las superficies marcadas
if len(facet_indices) > 0:
    indices_flat = np.concatenate(facet_indices)
    markers_flat = np.concatenate(facet_markers)
    sort_order = np.argsort(indices_flat)
    facet_tags = mesh.meshtags(domain, fdim, indices_flat[sort_order], markers_flat[sort_order])
    ds_custom = ufl.Measure("ds", domain=domain, subdomain_data=facet_tags)
else:
    ds_custom = ufl.Measure("ds", domain=domain)

# -----------------------------------------------------------------------------
# 4.4. FORMULACIÓN VARIACIONAL MECÁNICA Y CONVERSIÓN N -> MPa
# -----------------------------------------------------------------------------
u = ufl.TrialFunction(V)
v = ufl.TestFunction(V)
a = ufl.inner(sigma_efectivo(u), ufl.sym(ufl.grad(v))) * ufl.dx

# Inicializamos el lado derecho (Cargas) a 0
cero_vector = fem.Constant(domain, default_scalar_type((0.0, 0.0, 0.0)))
L_mecanico = ufl.inner(cero_vector, v) * ufl.dx

# Convertimos automáticamente las fuerzas a presiones usando el área real
for m_id, datos in fuerzas_aplicadas.items():
    area_form = fem.form(fem.Constant(domain, default_scalar_type(1.0)) * ds_custom(m_id))
    area_superficie = domain.comm.allreduce(fem.assemble_scalar(area_form), op=MPI.SUM)
    
    if area_superficie > 0:
        vector_N = np.array(_marco_cc.R @ np.asarray(datos["vector_N"], float), dtype=default_scalar_type)
        vector_T_MPa = vector_N / area_superficie
        T_const = fem.Constant(domain, vector_T_MPa)
        L_mecanico += ufl.inner(T_const, v) * ds_custom(m_id)
        
        presion_neta = np.linalg.norm(vector_T_MPa)
        datos["area_mm2"] = float(area_superficie)        # para el informe (PASO 3)
        datos["presion_MPa"] = float(presion_neta)
        print(f"   -> Load '{datos['nombre']}': {np.linalg.norm(vector_N):.1f} N spread over {area_superficie:.2f} mm² (net pressure {presion_neta:.2f} MPa)")

        # GUARDIA DE ÁREA ASTILLA. Que la región coja CERO caras ya se avisa; el caso
        # traicionero es que coja una esquirla: la carga se vuelve puntual, la presión se
        # dispara y el resultado sale varias veces mayor sin que nada falle. Caso real: una
        # cara "Y_min" con normal "+Y" (que se contradicen: en Y_min la normal saliente es -Y)
        # dejó 0.24 mm² de 1490 y multiplicó por 9 el desplazamiento.
        # Referencia mesh-relativa: menos de ~3 elementos de superficie (3·h²) no es una
        # superficie, es un punto.
        _h_elem = float(voxel_size)
        _area_min = 3.0 * _h_elem ** 2
        if area_superficie < _area_min:
            _msg = (f"the load '{datos['nombre']}' is spread over only {area_superficie:.2f} mm² "
                    f"(fewer than 3 elements): it is a POINT load, not a surface. The pressure "
                    f"({presion_neta:.1f} MPa) and the result are NOT reliable. Check the region")
            if datos.get("tipo") == "end" and datos.get("normal"):
                _cara = str(datos.get("cara", "")).upper()
                _nrm = str(datos["normal"]).upper()
                _eje = _cara.split("_")[0] if "_" in _cara else ""
                _esperada = ("-" if _cara.endswith("MIN") else "+") + _eje
                if _eje and _nrm.replace(" ", "") != _esperada:
                    _msg += (f": the normal '{datos['normal']}' CONTRADICTS the face '{datos.get('cara')}' "
                             f"(on that face the outward normal is '{_esperada}'). Use '{_esperada}' "
                             f"or remove 'normal' (an 'end' region already defines the face)")
            print(f"   ⚠️  {_msg}.")
            avisos_preproceso.append(_msg)

# Construimos la Carga Térmica con Gradiente Z (Warping)
if config.get("carga_termica", {}).get("activar", False):
    print("3.5. Applying the thermal load...")
    alpha = material_properties["material_filamento"]["alpha_xyz"]
    dT_max = config["carga_termica"]["delta_T_Celsius"]

    # 1. Extraemos las dimensiones reales de la pieza desde la malla
    coords = domain.geometry.x
    z_min = np.min(coords[:, 2])
    z_max = np.max(coords[:, 2])
    altura_total = z_max - z_min

    # Protección matemática para mallas planas en 2D
    if altura_total <= 0:
        altura_total = 1.0  

    # 2. Invocamos a la coordenada espacial Z dentro del motor de FEniCSx
    x = ufl.SpatialCoordinate(domain)
    z = x[2]

    # 3. La magia: Función de temperatura interpolada
    # Si z = z_min -> dT_gradiente = 0 (Cama caliente, no encoge)
    # Si z = z_max -> dT_gradiente = dT_max (Techo frío, encogimiento máximo)
    dT_gradiente = dT_max * ((z - z_min) / altura_total)

    # 4. Tensor de deformación térmica (ahora es un campo continuo que varía con la altura)
    eps_termica = ufl.as_tensor([
        [alpha[0]*dT_gradiente, 0, 0],
        [0, alpha[1]*dT_gradiente, 0],
        [0, 0, alpha[2]*dT_gradiente]
    ])

    # Convertimos esa deformación térmica en el "esfuerzo tractor" de contracción
    sigma_termico = calcular_esfuerzo(eps_termica, C_eff_rotada)
    L_termico = ufl.inner(sigma_termico, ufl.sym(ufl.grad(v))) * ufl.dx
else:
    cero_vector = fem.Constant(domain, default_scalar_type((0.0, 0.0, 0.0)))
    L_termico = ufl.inner(cero_vector, v) * ufl.dx
    sigma_termico = ufl.as_tensor([[0,0,0],[0,0,0],[0,0,0]])
    # Sin carga térmica => deformación térmica nula (necesaria en la recuperación de tensión)
    eps_termica = ufl.as_tensor([[0,0,0],[0,0,0],[0,0,0]])

# Principio de Superposición (Suma de fuerzas reales + fuerzas térmicas)
L_total = L_mecanico + L_termico

# =============================================================================
# 5. RESOLUCIÓN DEL SISTEMA (matriz ensamblada UNA vez + GAMG con near-nullspace)
# =============================================================================
print0("5. Solving (CG + GAMG with rigid-body modes)...")
from dolfinx import la
from dolfinx.fem.petsc import assemble_matrix, assemble_vector, apply_lifting, set_bc

def construir_nullspace_rigido(V):
    """Construye el near-nullspace de los 6 modos de cuerpo rígido (3 traslaciones
    + 3 rotaciones). GAMG lo necesita para converger rápido en elasticidad,
    especialmente con el alto contraste de rigidez del aire SIMP (1e-6).
    Espacio bloqueado (bs=3): el dof del nodo n, componente i, es n*bs + i."""
    bs = V.dofmap.index_map_bs
    ns_vecs = [la.vector(V.dofmap.index_map, bs) for _ in range(6)]
    arrays = [n.array for n in ns_vecs]

    x = V.tabulate_dof_coordinates()   # (num_nodos, 3), una posición por nodo/bloque
    num_nodos = x.shape[0]
    d = [np.arange(num_nodos) * bs + i for i in range(3)]  # dofs de cada componente

    # Traslaciones en X, Y, Z
    arrays[0][d[0]] = 1.0
    arrays[1][d[1]] = 1.0
    arrays[2][d[2]] = 1.0
    # Rotaciones: r×e_k linealizado (alrededor de Z, X, Y)
    arrays[3][d[0]] = -x[:, 1]; arrays[3][d[1]] = x[:, 0]   # rot Z: (-y, x, 0)
    arrays[4][d[0]] = x[:, 2];  arrays[4][d[2]] = -x[:, 0]   # rot Y: (z, 0, -x)
    arrays[5][d[1]] = -x[:, 2]; arrays[5][d[2]] = x[:, 1]    # rot X: (0, -z, y)

    for n in ns_vecs:
        n.scatter_forward()
    la.orthonormalize(ns_vecs)
    petsc_vecs = [n.petsc_vec for n in ns_vecs]
    return PETSc.NullSpace().create(vectors=petsc_vecs, comm=V.mesh.comm)

termico_activo = config.get("carga_termica", {}).get("activar", False)

# CORTE RÁPIDO: sin NINGÚN anclaje válido (Dirichlet) la pieza está suelta -> el sistema es
# singular (movimiento de sólido rígido) y el solver iterativo giraría miles de veces (GAMG +
# hypre) antes de rendirse. No tiene sentido intentarlo: fallar YA con un mensaje claro.
if not bcs:
    print0("\n✗ NO VALID SUPPORTS: no support caught any mesh face, so the part is NOT HELD "
           "(it would float freely). The problem has no solution.")
    if config.get("condiciones_contorno", {}).get("anclajes"):
        print0("   -> Supports are defined, but their region does not match the mesh. "
               "Check the regions against the part's bounding box.")
    else:
        print0("   -> No support is defined. Add at least one.")
    sys.exit(1)

try:
    t_solve = time.perf_counter()
    # --- Ensamblaje ÚNICO de la matriz de rigidez (reutilizada para todos los RHS) ---
    a_form = fem.form(a)
    A = assemble_matrix(a_form, bcs=bcs)
    A.assemble()
    if avanzado(config, "espacio_nulo"):
        A.setNearNullSpace(construir_nullspace_rigido(V))

    # --- KSP: CG + precondicionador. Instrumentado para diagnóstico de escalabilidad ---
    # ESCALABILIDAD: el solver directo (LU) no escala — su memoria/tiempo crecen sin
    # límite con el nº de DOF. Por eso (a) hay una CADENA de multigrids algebraicos
    # (GAMG <-> hypre BoomerAMG: cada uno converge mejor en distintos casos de alto
    # contraste de rigidez) ANTES de tocar LU, y (b) LU tiene un TOPE de DOF: si el
    # sistema lo supera, NO se intenta a ciegas (riesgo real de agotar RAM o colgarse
    # minutos/horas) — se informa con claridad y se sugiere refinar menos.
    ndofs = V.dofmap.index_map.size_global * V.dofmap.index_map_bs
    pc_tipo = str(avanzado(config, "precondicionador"))     # gamg | hypre | jacobi | lu (solver.method)
    max_it = int(avanzado(config, "max_iteraciones"))       # tope: nunca girar sin fin
    lu_dof_limit = int(avanzado(config, "limite_gdl_lu"))
    directo = pc_tipo in ("lu", "cholesky", "mumps", "direct")
    print0(f"   -> {ndofs:,} degrees of freedom  |  precond: {pc_tipo}  |  max iter: {max_it}")

    def _comprobar_limite_lu(motivo):
        if ndofs > lu_dof_limit:
            raise RuntimeError(
                f"The system has {ndofs:,} DOF, above the safe limit of {lu_dof_limit:,} for the direct "
                f"solver (LU) (its memory and time do NOT scale; it could run out of RAM or hang). "
                f"{motivo} Use a coarser mesh (mesh.level) or, if you have RAM to spare, raise "
                f"solver.direct_dof_limit.")

    def _ksp_directo():
        k = PETSc.KSP().create(domain.comm)
        k.setOperators(A)
        k.setType("preonly")
        k.getPC().setType("lu")
        return k

    def _ksp_iterativo(pc, suavizador_sor=False):
        k = PETSc.KSP().create(domain.comm)
        k.setOperators(A)
        k.setType("cg")
        k.getPC().setType(pc)
        if suavizador_sor:
            # GAMG con suavizador Richardson + SOR en vez de Chebyshev. Con mucho contraste de
            # rigidez (pieza hueca: plástico junto a huecos un millón de veces más blandos), la
            # estimación de autovalores de Chebyshev falla y el precondicionador sale indefinido.
            k.setOptionsPrefix("sor_")
            _o = PETSc.Options()
            _o["sor_mg_levels_ksp_type"] = "richardson"
            _o["sor_mg_levels_pc_type"] = "sor"
        k.setTolerances(rtol=1e-8, max_it=max_it)
        k.setNormType(PETSc.KSP.NormType.UNPRECONDITIONED)
        k.setFromOptions()
        if avanzado(config, "monitor_ksp"):   # ver la curva del residuo (solver.show_residual)
            k.setMonitor(lambda kk, it, rn: print0(f"      CG it {it:5d}   residuo {rn:.3e}")
                         if it % 50 == 0 else None)
        return k

    if directo:
        _comprobar_limite_lu("(solver directo pedido explícitamente en solver.method.)")
        ksp = _ksp_directo()
    else:
        ksp = _ksp_iterativo(pc_tipo)

    _ETIQUETA = {"Desplazamiento_Mecanico": "the mechanical load case", "Desplazamiento_Termico": "the thermal load case"}

    def resolver_rhs(L_expr, nombre):
        b = assemble_vector(fem.form(L_expr))
        apply_lifting(b, [a_form], bcs=[bcs])
        b.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)
        set_bc(b, bcs)
        uh = fem.Function(V, name=nombre)
        ksp.solve(b, uh.x.petsc_vec)
        uh.x.scatter_forward()
        if ksp.getConvergedReason() >= 0:
            return uh, (-1 if directo else ksp.getIterationNumber()), ("lu" if directo else pc_tipo)

        if directo:
            # LU YA era el método pedido y falló: no hay nada más que escalar (sistema
            # singular -> probable movimiento de sólido rígido). No tiene sentido reintentar.
            raise RuntimeError(f"The direct solver (LU) did not converge for {_ETIQUETA.get(nombre, nombre)}. "
                               f"Probably a rigid-body motion (not enough supports) or a degenerate mesh.")

        # --- Escalón 2: GAMG con suavizador SOR (robusto con alto contraste de rigidez) ---
        razon = ksp.getConvergedReason()
        if pc_tipo == "gamg":
            print0(f"   ⚠ CG+GAMG did not converge for {_ETIQUETA.get(nombre, nombre)} (reason {razon}); trying GAMG with "
                   f"an SOR smoother...")
            ksp_sor = _ksp_iterativo("gamg", suavizador_sor=True)
            ksp_sor.solve(b, uh.x.petsc_vec)
            uh.x.scatter_forward()
            if ksp_sor.getConvergedReason() >= 0:
                return uh, ksp_sor.getIterationNumber(), "gamg+sor"
            razon = ksp_sor.getConvergedReason()

        # --- Escalón 3: el OTRO multigrid, solo en sistemas pequeños ---
        # BoomerAMG en elasticidad 3D llena el operador grueso: con un millón de incógnitas pasó
        # de 8 GB y además divergió. Por encima del límite no se intenta.
        otro_pc = "hypre" if pc_tipo != "hypre" else "gamg"
        hypre_dof_limit = int(avanzado(config, "limite_gdl_hypre"))
        if otro_pc != "hypre" or ndofs <= hypre_dof_limit:
            print0(f"   ⚠ The iterative solver did not converge for {_ETIQUETA.get(nombre, nombre)} (reason {razon}); "
                   f"trying CG+{otro_pc.upper()}...")
            ksp2 = _ksp_iterativo(otro_pc)
            ksp2.solve(b, uh.x.petsc_vec)
            uh.x.scatter_forward()
            if ksp2.getConvergedReason() >= 0:
                return uh, ksp2.getIterationNumber(), otro_pc

        # --- Escalón 3: ambos multigrids agotados -> LU, acotado por nº de DOF ---
        print0(f"   ⚠ No iterative solver converged for {_ETIQUETA.get(nombre, nombre)}; retrying with the direct solver (LU)...")
        _comprobar_limite_lu(f"The iterative solvers did not converge for {_ETIQUETA.get(nombre, nombre)}.")
        ksp_lu = _ksp_directo()
        ksp_lu.solve(b, uh.x.petsc_vec)
        uh.x.scatter_forward()
        if ksp_lu.getConvergedReason() < 0:
            raise RuntimeError(f"Neither the multigrid solvers nor LU converged for {_ETIQUETA.get(nombre, nombre)}. "
                               f"Probably a rigid-body motion (not enough supports) or a degenerate mesh.")
        return uh, -1, "lu"   # -1 marca que se usó el solver directo

    # 1. Desplazamiento por fuerzas mecánicas (siempre)
    uh_mec, it_mec, metodo_mec = resolver_rhs(L_mecanico, "Desplazamiento_Mecanico")
    print0(f"   -> Mechanical solve: {it_mec} CG+{metodo_mec.upper()} iterations"
           if it_mec != -1 else f"   -> Mechanical solve: direct solver (LU)")

    # 2. Desplazamiento térmico (solo si hay carga térmica; reusa A y el KSP)
    uh_term = fem.Function(V, name="Desplazamiento_Termico")
    if termico_activo:
        uh_term_sol, it_term, metodo_term = resolver_rhs(L_termico, "Desplazamiento_Termico")
        uh_term.x.array[:] = uh_term_sol.x.array
        print0(f"   -> Thermal solve: {it_term} CG+{metodo_term.upper()} iterations"
               if it_term != -1 else "   -> Thermal solve: direct solver (LU)")

    # 3. Desplazamiento total por SUPERPOSICIÓN EXACTA (operador lineal + BCs homogéneas)
    uh_tot = fem.Function(V, name="Desplazamiento_Total")
    uh_tot.x.array[:] = uh_mec.x.array + uh_term.x.array
    uh_tot.x.scatter_forward()

    flecha_maxima = float(np.linalg.norm(uh_tot.x.array.reshape(-1, 3), axis=1).max())  # MAGNITUD del vector
    print0(f"   -> Max total displacement: {flecha_maxima:.4f} mm "
           f"(solved in {time.perf_counter() - t_solve:.1f} s)")

except RuntimeError as e:
    print0("\n✗ The linear solver (PETSc) failed to solve the system.")
    print0("   -> LIKELY CAUSES: not enough supports (the part is free to move), a disconnected piece "
           "of the part, or an ill-conditioned system: check the mesh quality line in step 1 (many poor "
           "or flat tetrahedra) and try another mesh.level or mesh.surface_edge_mm.")
    print0(f"   -> Technical detail: {e}")
    sys.exit(1)

# =============================================================================
# 6. POSTPROCESADO AVANZADO Y TELEMETRÍA
# =============================================================================
print("5. Computing result fields (Tsai-Wu, Von Mises, stress tensor, FoS)...")
dim = domain.topology.dim # Nos aseguramos de que sabe que estamos en 3D

# Espacio para escalares (Tsai-Wu, FoS, Von Mises)
W_escalar = fem.functionspace(domain, ("DG", 0))

# Espacio para tensores (Tensor de Tensiones 3x3)
W_tensor = fem.functionspace(domain, ("DG", 0, (dim, dim)))

# Extraemos las resistencias del JSON
res = material_properties["resistencias_rotura_MPa"]
XT, XC = res["X_T"], res["X_C"]
YT, YC = res["Y_T"], res["Y_C"]
ZT, ZC = res["Z_T"], res["Z_C"]
SXY, SYZ, SXZ = res["S_XY"], res["S_YZ"], res["S_XZ"]

F1, F2, F3 = (1/XT)-(1/XC), (1/YT)-(1/YC), (1/ZT)-(1/ZC)
F11, F22, F33 = 1/(XT*XC), 1/(YT*YC), 1/(ZT*ZC)
F44, F55, F66 = 1/(SYZ**2), 1/(SXZ**2), 1/(SXY**2)
F12, F13, F23 = -0.5*np.sqrt(F11*F22), -0.5*np.sqrt(F11*F33), -0.5*np.sqrt(F22*F33)

# CÁLCULO DE LA TENSIÓN REAL: termoelasticidad => σ = C:(ε_total - ε_térmica).
# CORRECCIÓN (2026-06-16): antes se hacía σ = C:ε_total (sin restar la eigenstrain
# térmica), lo que daba tensión falsa en cuanto la carga térmica estaba activa.
# Verificado con verificacion/test_termico.py (bloque libre bajo gradiente => σ≈0).
s_real = calcular_esfuerzo(ufl.sym(ufl.grad(uh_tot)) - eps_termica, C_eff_rotada)

# TENSIÓN EN EL MATERIAL de pared y piel: la que soporta el plástico a la deformación del elemento.
# La homogeneizada s_real es una media sobre fases muy distintas. El relleno se evalúa aparte.
s_relleno = calcular_esfuerzo(ufl.sym(ufl.grad(uh_tot)) - eps_termica, C_relleno_rot)


def _tensiones_capa(theta):
    """Tensión en una capa de cordón a la deformación del elemento, en los ejes del cordón
    (1 = a lo largo, 2 = a través en el plano, 3 = Z). Las dos capas de un laminado ±θ comparten
    deformación (están pegadas) pero no tensión."""
    sm = calcular_esfuerzo(ufl.sym(ufl.grad(uh_tot)) - eps_termica, rotar_matriz_C(C_filamento, theta))
    m, n = ufl.cos(theta), ufl.sin(theta)
    sx, sy, sz = sm[0, 0], sm[1, 1], sm[2, 2]
    sxy, sxz, syz = sm[0, 1], sm[0, 2], sm[1, 2]
    return (m**2 * sx + n**2 * sy + 2*m*n * sxy,
            n**2 * sx + m**2 * sy - 2*m*n * sxy,
            sz,
            m * syz - n * sxz,
            n * syz + m * sxz,
            -m*n * sx + m*n * sy + (m**2 - n**2) * sxy)


def _fos_tsai_wu(t):
    """FoS de Tsai-Wu: raíz positiva de A·FoS² + B·FoS - 1 = 0, en la forma racionalizada
    2 / (B + √(B² + 4A)), que no cancela cuando A << B² (con (-B + √D)/(2A) salía FoS = 0 falso).
    NO usar ufl.sqrt(expr**2) ni ufl.abs() en las guardas: FFCx generaba código JIT incorrecto y
    corrompía los campos interpolados después."""
    a1, a2, a3, a23, a13, a12 = t
    A = (F11*a1**2 + F22*a2**2 + F33*a3**2 + F44*a23**2 + F55*a13**2 + F66*a12**2
         + 2.0*F12*a1*a2 + 2.0*F13*a1*a3 + 2.0*F23*a2*a3)
    B = F1*a1 + F2*a2 + F3*a3
    D = ufl.max_value(B**2 + 4.0*A, 0.0)
    f = ufl.conditional(D < 1e-20, 15.0, 2.0 / ufl.max_value(B + ufl.sqrt(D), 1e-10))
    f = ufl.conditional(f > 15.0, 15.0, f)
    return ufl.conditional(f < 0.0, 15.0, f), A + B


# Pared y piel: laminado de dos capas (theta_func, theta_func_b). Manda la capa que antes falla, y
# sus tensiones locales son las que se informan (Tsai-Wu, Hashin, Von Mises).
_t_a, _t_b = _tensiones_capa(theta_func), _tensiones_capa(theta_func_b)
_fos_a, _tw_a = _fos_tsai_wu(_t_a)
_fos_b, _tw_b = _fos_tsai_wu(_t_b)
_manda_a = ufl.le(_fos_a, _fos_b)
s1, s2, s3, s23, s13, s12 = (ufl.conditional(_manda_a, x, y) for x, y in zip(_t_a, _t_b))

# 1. ÍNDICE DE TSAI-WU de la capa que manda
tsai_wu = ufl.conditional(_manda_a, _tw_a, _tw_b)
expr_tw = fem.Expression(tsai_wu, W_escalar.element.interpolation_points)
sigma_tw = fem.Function(W_escalar, name="Tsai_Wu_Index")
sigma_tw.interpolate(expr_tw)

# 2. FACTOR DE SEGURIDAD de pared y piel: el de la peor capa
fos_limitado = ufl.min_value(_fos_a, _fos_b)
fos_limitado = ufl.conditional(vf_solido < 0.1, 15.0, fos_limitado)   # sin pared ni piel: lo evalúa el relleno

fos_expr = fem.Expression(fos_limitado, W_escalar.element.interpolation_points)
fos_func = fem.Function(W_escalar, name="Factor_de_Seguridad")
fos_func.interpolate(fos_expr)

# 2.b FoS DEL RELLENO: tensión macroscópica de la fase, en los ejes de la celda, frente a la
# resistencia macroscópica de la celda en cada modo (homogeneizar.py). Criterio cuadrático.
_c, _s = ufl.cos(theta_relleno), ufl.sin(theta_relleno)
_rx, _ry, _rz = s_relleno[0,0], s_relleno[1,1], s_relleno[2,2]
_rxy, _rxz, _ryz = s_relleno[0,1], s_relleno[0,2], s_relleno[1,2]
_r1 = _c**2*_rx + _s**2*_ry + 2*_c*_s*_rxy
_r2 = _s**2*_rx + _c**2*_ry - 2*_c*_s*_rxy
_r12 = -_c*_s*_rx + _c*_s*_ry + (_c**2 - _s**2)*_rxy
_r13 = _c*_rxz + _s*_ryz
_r23 = -_s*_rxz + _c*_ryz
indice_relleno = ufl.sqrt((_r1/(XT*S_xy))**2 + (_r2/(XT*S_xy))**2 + (_rz/(ZT*S_z))**2
                          + (_r13/(XT*S_sh))**2 + (_r23/(XT*S_sh))**2 + (_r12/(XT*S_sxy))**2 + 1e-30)
hay_relleno = ufl.conditional(ufl.And(ufl.ge(1.0 - vf_solido, 0.1), ufl.ge(vf_celular, 0.005)), 1.0, 0.0)
fos_relleno_expr = ufl.conditional(ufl.gt(hay_relleno, 0.5), ufl.min_value(1.0 / indice_relleno, 15.0), 15.0)
fos_relleno_func = fem.Function(W_escalar, name="FoS_Relleno")
fos_relleno_func.interpolate(fem.Expression(fos_relleno_expr, W_escalar.element.interpolation_points))
fos_solido_array = fos_func.x.array.copy()
fos_relleno_array = fos_relleno_func.x.array.copy()
fos_func.x.array[:] = np.minimum(fos_solido_array, fos_relleno_array)   # el campo muestra el peor

# 3. TENSIÓN DE VON MISES en el material: en pared y piel directa; en el relleno, la que le lleva
# a su índice de fallo (la media de la celda no es la tensión que soportan sus líneas).
von_mises = ufl.conditional(ufl.lt(vf_solido, 0.1), XT * indice_relleno,
    ufl.sqrt(0.5 * ((s1-s2)**2 + (s2-s3)**2 + (s3-s1)**2 + 6*(s12**2 + s23**2 + s13**2))))
vm_expr = fem.Expression(von_mises, W_escalar.element.interpolation_points)
vm_func = fem.Function(W_escalar, name="Von_Mises_MPa")
vm_func.interpolate(vm_expr)

# 4. TENSOR DE TENSIONES (Para saber exactamente CÓMO rompe)
sigma_expr = fem.Expression(s_real, W_tensor.element.interpolation_points)
sigma_tensor_func = fem.Function(W_tensor, name="Tensor_Tensiones_MPa")
sigma_tensor_func.interpolate(sigma_expr)

# 5. CRITERIOS DE HASHIN ADAPTADOS A FDM (3D, distinguen rotura de cordón vs delaminación)
# Convención de ejes: 1 = dirección del hilo (fuerte), 2 = transversal en el plano de capa,
# 3 = Z = ENTRE CAPAS (adhesión, el eslabón débil del FDM). El criterio de matriz DEBE ver
# σ3 y Z_T: si tiras en Z separando capas, la pieza delamina aunque el cordón esté intacto.
s2_t = ufl.conditional(s2 > 0, s2, 0.0)   # parte traccional (la compresión no despega)
s3_t = ufl.conditional(s3 > 0, s3, 0.0)

# Fallo de FIBRA (rotura del cordón): tracción/compresión a lo largo del hilo (dir. 1).
hashin_fibra = ufl.conditional(s1 > 0, (s1 / XT)**2, (s1 / XC)**2)
expr_h_fibra = fem.Expression(hashin_fibra, W_escalar.element.interpolation_points)
func_h_fibra = fem.Function(W_escalar, name="Hashin_Rotura_Hilo")
func_h_fibra.interpolate(expr_h_fibra)

# Fallo de MATRIZ / DELAMINACIÓN (3D): despegue ENTRE CAPAS (σ3 vs Z_T, cortantes 13 y 23) o
# separación lateral de hilos en el plano (σ2 vs Y_T, cortante 12). Antes ignoraba σ3 y Z_T
# -> daba un modo de fallo falso ante cargas en Z. (El veredicto FoS ya era 3D vía Tsai-Wu.)
hashin_matriz = ((s2_t / YT)**2 + (s3_t / ZT)**2
                 + (s12 / SXY)**2 + (s13 / SXZ)**2 + (s23 / SYZ)**2)

expr_h_matriz = fem.Expression(hashin_matriz, W_escalar.element.interpolation_points)
func_h_matriz = fem.Function(W_escalar, name="Hashin_Despegue_Capas")
func_h_matriz.interpolate(expr_h_matriz)

print("6. Saving the results...")
output_xdmf_path = config["archivos"]["output_xdmf"]

# XDMF clásico exige funciones de grado = grado de la malla (1). Si usamos
# elementos de orden 2, interpolamos los desplazamientos a un espacio lineal
# SOLO para visualización (el cálculo numérico se hizo a orden 2). Los campos
# de tensión ya son DG0 y se escriben sin problema.
def a_lineal_para_visualizar(u_alto, nombre):
    if orden_elemento == 1:
        return u_alto
    V_lin = fem.functionspace(domain, ("Lagrange", 1, (dim,)))
    u_lin = fem.Function(V_lin, name=nombre)
    u_lin.interpolate(u_alto)
    return u_lin

uh_mec_vis = a_lineal_para_visualizar(uh_mec, "Desplazamiento_Mecanico")
uh_term_vis = a_lineal_para_visualizar(uh_term, "Desplazamiento_Termico")
uh_tot_vis = a_lineal_para_visualizar(uh_tot, "Desplazamiento_Total")

with io.XDMFFile(MPI.COMM_WORLD, output_xdmf_path, "w") as xdmf:
    xdmf.write_mesh(domain)
    xdmf.write_function(uh_mec_vis)
    xdmf.write_function(uh_term_vis)
    xdmf.write_function(uh_tot_vis)
    xdmf.write_function(sigma_tw)
    xdmf.write_function(fos_func)       # NUEVO
    xdmf.write_function(vm_func)        # NUEVO
    xdmf.write_function(sigma_tensor_func) # NUEVO
    xdmf.write_function(func_h_fibra)   # NUEVO
    xdmf.write_function(func_h_matriz)  # NUEVO

# -----------------------------------------------------------------------------
# EXPORTA .vtu PARA EL INFORME (PASO 3). pyvista hace segfault al leer el XDMF de
# dolfinx, pero lee .vtu de forma perfecta (y ParaView también lo abre). Este .vtu
# lleva el desplazamiento (puntos) y las tensiones clave (celdas) listos para
# renderizar. Defensivo: si pyvista no está, el solver NO falla.
# -----------------------------------------------------------------------------
try:
    import pyvista as _pv
    from dolfinx import plot as _plot
    _V_lin = uh_tot_vis.function_space               # P1 (orden 1) en ambos casos
    _topo, _ctypes, _geom = _plot.vtk_mesh(_V_lin)
    _grid = _pv.UnstructuredGrid(_topo, _ctypes, _geom)
    _grid.point_data["Desplazamiento_mm"] = uh_tot_vis.x.array.reshape(_geom.shape[0], 3)
    _grid.cell_data["Von_Mises_MPa"] = vm_func.x.array
    _grid.cell_data["Tsai_Wu"] = sigma_tw.x.array
    _grid.cell_data["Factor_Seguridad"] = fos_func.x.array
    _grid.cell_data["FoS_Paredes_Pieles"] = fos_solido_array
    _grid.cell_data["FoS_Relleno"] = fos_relleno_array
    _grid.cell_data["Tension_media_MPa"] = sigma_tensor_func.x.array.reshape(-1, 9)
    _grid.cell_data["Fraccion_Pared"] = vf_wall.x.array
    _grid.cell_data["Fraccion_Piel"] = vf_skin.x.array
    _grid.cell_data["Fraccion_Relleno"] = vf_infill.x.array
    _grid.cell_data["Direccion_Cordon_deg"] = np.degrees(theta_func.x.array)
    _vtu_path = os.path.join(os.path.dirname(output_xdmf_path), "resultados.vtu")
    _grid.save(_vtu_path)
    print0(f"   -> Exported {_vtu_path} (for the PDF report and ParaView)")
except Exception as _e:
    print0(f"   ⚠ Could not export the .vtu for the report ({_e}). The XDMF is still available.")

# -----------------------------------------------------------------------------
# RESULTADOS PARA EL VISOR DE LA INTERFAZ, en el marco del STL (exportar_web.py).
# -----------------------------------------------------------------------------
try:
    from dolfinx import plot as _plot
    from exportar_web import calidad_tets, campos_material, escribir as _escribir_web
    _topo, _, _geom = _plot.vtk_mesh(uh_tot_vis.function_space)
    _tets = _topo.reshape(-1, 5)[:, 1:]
    _marco = MarcoSTL(_datos_meta)
    _u = uh_tot_vis.x.array.reshape(_geom.shape[0], 3)
    _sig = sigma_tensor_func.x.array.reshape(-1, 3, 3)
    _sig = np.einsum("ji,njk,kl->nil", _marco.R, _sig, _marco.R)      # al marco del STL
    _prin = np.linalg.eigvalsh(0.5 * (_sig + _sig.transpose(0, 2, 1)))
    _c = lambda i, n, d, u, g="Element mean stress": {"id": i, "nombre": n, "grupo": g, "unidad": u,
                                                               "donde": "celda", "datos": d}
    _escribir_web(
        os.path.join(os.path.dirname(output_xdmf_path), "resultados_web.bin"), _marco.puntos(_geom), _tets,
        [_c("fos", "FoS (worst)", fos_func.x.array, "", "Failure"),
         _c("fos_paredes", "FoS walls and skins", fos_solido_array, "", "Failure"),
         _c("fos_relleno", "FoS infill", fos_relleno_array, "", "Failure"),
         _c("tsai_wu", "Tsai-Wu index", sigma_tw.x.array, "", "Failure"),
         {"id": "u", "nombre": "Displacement", "grupo": "Displacement", "unidad": "mm", "donde": "punto",
          "datos": _marco.direcciones(_u)},
         _c("vm", "Von Mises in the material", vm_func.x.array, "MPa", "Stress"),
         _c("s1", "Max principal σ1", _prin[:, 2], "MPa"), _c("s3", "Min principal σ3", _prin[:, 0], "MPa"),
         _c("sxx", "σxx", _sig[:, 0, 0], "MPa"), _c("syy", "σyy", _sig[:, 1, 1], "MPa"),
         _c("szz", "σzz", _sig[:, 2, 2], "MPa"), _c("sxy", "τxy", _sig[:, 0, 1], "MPa"),
         _c("sxz", "τxz", _sig[:, 0, 2], "MPa"), _c("syz", "τyz", _sig[:, 1, 2], "MPa")]
        + campos_material(vf_wall.x.array, vf_skin.x.array, vf_infill.x.array, theta_func.x.array)
        + [_c("calidad", "Element quality", calidad_tets(_geom, _tets), "", "Mesh")],
        meta={"fos_objetivo": float(config.get("informe", {}).get("fos_objetivo", 2.0))})
    print0("   -> Exported the results for the interface viewer")
except Exception as _e:
    print0(f"   ⚠ Could not export the results for the viewer ({_e}).")

# =============================================================================
# 7. EXTRACCIÓN DE DATOS, LOCALIZACIÓN CRÍTICA Y REPORTE (API OUT)
# =============================================================================
print("7. Writing the results report...")

# 1. Descarga de arrays a memoria local de CPU para análisis con NumPy
tw_array = sigma_tw.x.array
fos_array = fos_func.x.array
vm_array = vm_func.x.array
h_fibra_array = func_h_fibra.x.array
h_matriz_array = func_h_matriz.x.array

# 2. Buscamos el índice del vóxel donde Tsai-Wu es MÁXIMO (El punto más crítico)
idx_critico = np.argmax(tw_array)

# 3. Extraemos las coordenadas espaciales reales (X, Y, Z) de los centros de los vóxeles
coords_voxeles = W_escalar.tabulate_dof_coordinates()
posicion_critica = coords_voxeles[idx_critico]

# 4. Captura de valores clave
max_despl_tot = float(np.linalg.norm(uh_tot.x.array.reshape(-1, 3), axis=1).max())  # MAGNITUD (no componente)
max_tw = float(tw_array[idx_critico])
max_vm = float(np.max(vm_array))

# 4.b Estadística de campo (p99 por volumen): solo informativa, no decide el veredicto.
vol_cell = fem.Function(W_escalar)
vol_cell.x.array[:] = fem.assemble_vector(fem.form(ufl.TestFunction(W_escalar) * ufl.dx)).array

def _percentil_volumetrico(valores, vols, p):
    orden = np.argsort(valores)
    v_sorted = valores[orden]
    cum = np.cumsum(vols[orden]); cum = cum / cum[-1]
    return float(np.interp(p / 100.0, cum, v_sorted))

tw_p99 = _percentil_volumetrico(tw_array, vol_cell.x.array, 99.0)
vm_p99 = _percentil_volumetrico(vm_array, vol_cell.x.array, 99.0)

# FoS DE LA PIEZA: promedio del índice de fallo en un radio físico, apartando los apoyos (ver
# fallo.py). radio_critico = 2.5 cordones: por debajo no tiene sentido hablar de la tensión de un
# continuo. radio_apoyo: el canto de un apoyo ideal es singular y no representa ninguna sujeción real.
_par_fallo = config.get("fallo", {})
_w = float(_datos_meta["w_cordon"]) if "w_cordon" in _datos_meta.files else 0.4
radio_critico = float(_par_fallo.get("radio_critico_mm", 2.5 * _w))
radio_apoyo = max(float(_par_fallo.get("radio_apoyo_mm", 3.0)), 2.0 * voxel_size)
_facetas_apoyo = (np.concatenate([d["facets"] for d in anclajes_aplicados.values()])
                  if anclajes_aplicados else np.array([], dtype=np.int32))
_cerca_apoyo = np.zeros(len(fos_array), dtype=bool)
if len(_facetas_apoyo):
    _mid = mesh.compute_midpoints(domain, fdim, _facetas_apoyo)
    _cerca_apoyo = cKDTree(_mid).query(coords_voxeles, k=1)[0] <= radio_apoyo
fallo_solido = fos_de_pieza(fos_solido_array, vol_cell.x.array, coords_voxeles, radio_critico, _cerca_apoyo)
fallo_relleno = fos_de_pieza(fos_relleno_array, vol_cell.x.array, coords_voxeles, radio_critico, _cerca_apoyo)
fos_paredes, fos_relleno = fallo_solido["fos"], fallo_relleno["fos"]
manda_relleno = fos_relleno < fos_paredes
fallo = fallo_relleno if manda_relleno else fallo_solido
fos_pieza = fallo["fos"]     # el primer fallo local: nunca más optimista que cualquiera de las dos fases
idx_estructural = fallo["idx"]
fos_pico = min(fallo_solido["fos_pico"], fallo_relleno["fos_pico"])
_ap = [v for v in (fallo_solido["fos_apoyo"], fallo_relleno["fos_apoyo"]) if v is not None]
fos_apoyo = min(_ap) if _ap else None

# El punto crítico que se reporta y su diagnóstico.
posicion_critica = coords_voxeles[idx_estructural]
val_h_fibra_critico = float(h_fibra_array[idx_estructural])
val_h_matriz_critico = float(h_matriz_array[idx_estructural])
vf_critico = float(vf_wall.x.array[idx_estructural] + vf_skin.x.array[idx_estructural]
                   + vf_infill.x.array[idx_estructural])
posicion_pico = coords_voxeles[(fallo_solido if fallo_solido["fos_pico"] <= fallo_relleno["fos_pico"] else fallo_relleno)["idx_pico"]]

# El campo se acota a 15 por legibilidad; si el FoS ES 15, el valor real es ">= 15".
fos_saturado = bool(fos_pieza >= 15.0 - 1e-6)

# Trazabilidad: huella de los ficheros de entrada (¿este informe corresponde EXACTAMENTE
# a este STL/G-code/material?) + versión del motor.
def _sha1(path):
    try:
        h = hashlib.sha1()
        with open(path, "rb") as f:
            for bloque in iter(lambda: f.read(1 << 20), b""):
                h.update(bloque)
        return h.hexdigest()[:12]
    except Exception:
        return "n/d"

huellas_entradas = {
    "stl": _sha1(config["archivos"]["input_stl"]),
    "gcode": _sha1(config["archivos"]["input_gcode"]),
    "material": _sha1(args.mat),
}

# 5. DIAGNÓSTICO FORENSE AUTOMÁTICO EN EL PUNTO CRÍTICO (estructural, de-singularizado)
# Siempre se dice cómo empezaría el fallo en ese punto; si la pieza aguanta, es el modo que llegaría
# primero al aumentar la carga (antes decía "ninguno" aunque el FoS fuese 1.1).
if manda_relleno:
    _modo = "infill damage (its lines break locally; walls and skin stay whole)"
elif val_h_matriz_critico > val_h_fibra_critico:
    _modo = "delamination (layers separate, or neighbouring beads split apart)"
else:
    _modo = "bead fracture (the filament reaches its tensile limit)"
modo_fallo_predicho = (f"Fails by {_modo}" if fos_pieza < 1.0 else
                       f"Holds the load. If overloaded, it would start by {_modo}")

# =========================================================================
# 6. NUEVO: AUDITORÍA DE CONECTORES (MÉTODO DEL RESIDUAL EXACTO)
# =========================================================================
print("   Computing support reactions from the residual vector...")

# 1. Sincronizamos la memoria fantasma de MPI para asegurar continuidad de esfuerzos
uh_tot.x.scatter_forward()

# 2. Calculamos el vector residual global de la matriz: R = K*U - F_ext
R_form = ufl.action(a, uh_tot) - L_total
R_vec = fem.petsc.assemble_vector(fem.form(R_form))
R_vec.ghostUpdate(addv=PETSc.InsertMode.ADD_VALUES, mode=PETSc.ScatterMode.REVERSE)

auditoria_uniones = []

for m_id, datos in anclajes_aplicados.items():
    nombre = datos["nombre"]
    union = datos.get("union", {"tipo": "ideal"})
    tipo_union = union.get("tipo", "ideal")
    facets = datos["facets"]
    
    # Calculamos el área real del anclaje
    area_form = fem.form(fem.Constant(domain, default_scalar_type(1.0)) * ds_custom(m_id))
    area = domain.comm.allreduce(fem.assemble_scalar(area_form), op=MPI.SUM)
    
    if area > 0:
        # ---> LA CORRECCIÓN PRO: EXTRACCIÓN DIRECTA POR BLOQUES <---
        # 1. Obtenemos los IDs de los Nodos (Blocks) en la frontera
        dofs_bloque = fem.locate_dofs_topological(V, fdim, facets)
        
        # 2. Filtro MPI: Nos quedamos solo con los nodos que son propiedad de este procesador CPU
        num_dofs_local = V.dofmap.index_map.size_local
        dofs_owned = dofs_bloque[dofs_bloque < num_dofs_local]
        
        # 3. Desenrollamos la memoria (Mapeo a X, Y, Z exacto)
        dofs_x = dofs_owned * 3 + 0
        dofs_y = dofs_owned * 3 + 1
        dofs_z = dofs_owned * 3 + 2
        
        # 4. Sumamos el vector residual
        Fx = domain.comm.allreduce(np.sum(R_vec.array[dofs_x]), op=MPI.SUM)
        Fy = domain.comm.allreduce(np.sum(R_vec.array[dofs_y]), op=MPI.SUM)
        Fz = domain.comm.allreduce(np.sum(R_vec.array[dofs_z]), op=MPI.SUM)
        Fx, Fy, Fz = (float(c) for c in _marco_cc.direcciones(np.array([Fx, Fy, Fz])))   # al marco del STL
        
        F_magnitud = np.sqrt(Fx**2 + Fy**2 + Fz**2)
        
        estado_union = "OK"
        info_extra = "Ideal joint: no strength limit"
        
        if tipo_union == "adhesive":
            presion_media_MPa = F_magnitud / area
            limite_adhesivo = min(union.get("limite_traccion_MPa", 999), union.get("limite_cortante_MPa", 999))
            if presion_media_MPa > limite_adhesivo:
                estado_union = "FAILED (glue line separates)"
            info_extra = f"Glue pressure: {presion_media_MPa:.2f} MPa (limit {limite_adhesivo} MPa)"
            
        elif tipo_union == "bolt":
            # Extraemos radio real desde la configuración original del contorno
            radio = datos.get("radio")   # el de ESTE apoyo (antes leía la variable del último bucle)
            
            if radio:
                # El área que nos da FEM es la pared del cilindro: A = 2*pi*r * espesor
                # Despejamos espesor y calculamos área proyectada frontal (diámetro * espesor)
                espesor = area / (2 * np.pi * radio)
                area_proyectada = (2 * radio) * espesor
            else:
                # Fallback de emergencia si el usuario usó tipo 'caja' o 'end' para un tornillo
                area_proyectada = area / np.pi 
                
            aplastamiento_MPa = F_magnitud / area_proyectada
            limite_aplastamiento = union.get("limite_aplastamiento_MPa", 999)
            limite_cizalla_N = union.get("limite_cortante_N", 999999)
            
            if aplastamiento_MPa > limite_aplastamiento:
                estado_union = "FAILED (plastic crushed by the bolt)"
            elif F_magnitud > limite_cizalla_N:
                estado_union = "FAILED (bolt sheared)"
            info_extra = f"Bearing: {aplastamiento_MPa:.2f} MPa (limit {limite_aplastamiento} MPa)"
            
        auditoria_uniones.append({
            "anclaje": nombre,
            "tipo": tipo_union,
            "area_mm2": round(area, 2),
            "reaccion_N": {"Fx": round(Fx, 2), "Fy": round(Fy, 2), "Fz": round(Fz, 2), "Total": round(F_magnitud, 2)},
            "estado": estado_union,
            "detalle": info_extra
        })
        print(f"   -> {nombre} ({tipo_union}): reaction Fz = {Fz:.2f} N | total = {F_magnitud:.2f} N")

# 6.b METADATOS ENRIQUECIDOS PARA EL INFORME PROFESIONAL (PASO 3)
# Todo esto se imprimía por pantalla pero no se guardaba; el informe lo necesita.
_meta = np.load(cache_datos_path)
def _mg(k, d=None):
    if k not in _meta.files:
        return d
    v = _meta[k]
    return v.item() if v.ndim == 0 else v     # escalares con .item(); arrays tal cual

modelo_info = {
    "n_elementos": int(_mg("n_tetraedros", domain.topology.index_map(3).size_local)),
    "tipo_elemento": f"Lagrange tetrahedron, order {orden_elemento}"
                     + (" (quadratic, no locking)" if orden_elemento >= 2 else " (linear)"),
    "tamano_elemento_mm": round(float(_mg("voxel_size_usado", voxel_size)), 3),
    "escala_homogenizacion_mm": round(float(_mg("escala_homog_mm", 0.0)), 2),
    "densidad_referencia_macizo": round(rho_macizo, 3),
    "material_calibrado": bool(material_calibrado),
    "bbox_pieza_mm": [round(float(v), 2) for v in _mg("bbox_pieza_mm", np.zeros(3))],
    "alineacion_stl_gcode": {
        "rotacion_deg": round(float(_mg("align_ang_deg", 0.0)), 2),
        "error_medio_mm": round(float(_mg("align_err_mm", 0.0)), 3),
        "ambiguedad_simetria": bool(_mg("align_ambiguo", 0)),
    },
    "calidad_malla": {
        "jacobiano_escalado_min": (lambda v: None if np.isnan(v) else round(float(v), 3))(
            float(_mg("calidad_malla_min", np.nan))),
        "jacobiano_escalado_media": (lambda v: None if np.isnan(v) else round(float(v), 3))(
            float(_mg("calidad_malla_media", np.nan))),
        "pct_tets_pobres": (lambda v: None if np.isnan(v) else round(float(v), 2))(
            float(_mg("calidad_malla_pct_mala", np.nan))),
    },
    # Cuánto se aparta la piel de la malla del STL (mallador.fidelidad). None = caso preparado antes
    "fidelidad_malla": {
        "desviacion_max_mm": (lambda v: None if np.isnan(v) else round(float(v), 3))(
            float(_mg("fidelidad_desv_mm", np.nan))),
        "volumen_malla_sobre_stl": (lambda v: None if np.isnan(v) else round(float(v), 5))(
            float(_mg("fidelidad_vol_rel", np.nan))),
        "arista_objetivo_mm": (lambda v: None if np.isnan(v) else round(float(v), 3))(
            float(_mg("fidelidad_objetivo_mm", np.nan))),
    },
}

_NOMBRE_PC = {"gamg": "Algebraic multigrid (GAMG)", "hypre": "Algebraic multigrid (BoomerAMG/hypre)"}
solver_info = {
    "metodo": "Direct (LU)" if it_mec == -1 else f"Iterative (CG + {metodo_mec.upper()})",
    "iteraciones_cg": None if it_mec == -1 else int(it_mec),
    "tolerancia_rtol": 1e-8,
    "formulacion": "Displacement-based finite elements (Galerkin)",
    "precondicionador": "Direct LU factorisation" if it_mec == -1 else
                        f"{_NOMBRE_PC.get(metodo_mec, metodo_mec.upper())} with rigid-body near-null space",
    "convergido": True,
    "carga_termica_activa": bool(termico_activo),
    "patron_infill": patron_usuario,
    "patron_fuente": patron_fuente,
    "celda_relleno": celda_relleno,
    "angulo_relleno_deg": round(float(np.degrees(theta_relleno_rad)), 1),
}

caso_carga = {
    "anclajes": [{"nombre": a["nombre"], "tipo_union": a.get("union", {}).get("tipo", "ideal"),
                  "tipo": a.get("tipo"), "cara": a.get("cara"), "coords": a.get("coords"),
                  "triangulos": a.get("triangulos"), "stl": config["archivos"]["input_stl"],
                  "marco_stl": MarcoSTL(_datos_meta).a_dict()}
                 for a in anclajes_aplicados.values()],
    "fuerzas": [{"nombre": d["nombre"], "vector_N": [float(x) for x in d["vector_N"]],
                 "magnitud_N": round(float(np.linalg.norm(d["vector_N"])), 1),
                 "area_aplicacion_mm2": round(d.get("area_mm2", 0.0), 2),
                 "presion_MPa": round(d.get("presion_MPa", 0.0), 3),
                 "tipo": d.get("tipo"), "cara": d.get("cara"), "coords": d.get("coords"),
                 "normal": d.get("normal"), "triangulos": d.get("triangulos"),
                 "stl": config["archivos"]["input_stl"], "marco_stl": MarcoSTL(_datos_meta).a_dict()}
                for d in fuerzas_aplicadas.values()],
}

estadisticas_campo = {
    "von_mises_MPa": {"min": round(float(vm_array.min()), 2),
                      "media": round(float(vm_array.mean()), 2),
                      "max": round(float(vm_array.max()), 2)},
    "tsai_wu": {"min": round(float(tw_array.min()), 3),
                "media": round(float(tw_array.mean()), 3),
                "max": round(float(tw_array.max()), 3)},
}

# VERIFICACIÓN DE EQUILIBRIO: la resultante de reacciones debe ser igual y opuesta a
# la carga aplicada (3ª ley de Newton). Es la prueba de rigor del modelo numérico.
_carga_total = np.zeros(3)
for d in fuerzas_aplicadas.values():
    _carga_total += np.array(d["vector_N"], dtype=float)
_reac_total = np.zeros(3)
for u in auditoria_uniones:
    r = u["reaccion_N"]
    _reac_total += np.array([r["Fx"], r["Fy"], r["Fz"]])
_carga_mag = float(np.linalg.norm(_carga_total))
_residuo = float(np.linalg.norm(_carga_total + _reac_total))   # opuestas => suma ~0
verificacion_equilibrio = {
    "carga_aplicada_N": round(_carga_mag, 2),
    "reaccion_total_N": round(float(np.linalg.norm(_reac_total)), 2),
    "residuo_N": round(_residuo, 3),
    "error_relativo_pct": round(100.0 * _residuo / max(_carga_mag, 1e-9), 3),
    "equilibrio_ok": bool(_residuo < 0.01 * max(_carga_mag, 1e-9) + 1e-6),
}

# 7. Construcción del nuevo diccionario de reporte extendido
reporte = {
    "status": "success",
    # Identidad del caso: varios config*.json comparten la MISMA ruta de salida
    # (RESULTADOS/reporte_resultados.json), así que sin esto no hay forma de saber, a
    # posteriori, de qué pieza es un reporte concreto. checklist.py lo usa para no
    # validar (o entregar) por error el caso de OTRA pieza.
    "pieza": os.path.basename(config["archivos"]["input_stl"]),
    # Trazabilidad: versión del motor y huella SHA1 de las entradas exactas.
    "motor": {"version": LAMINAX_VERSION, "huella_entradas": huellas_entradas},
    "resultados": {
        "desplazamiento_total_max_mm": round(max_despl_tot, 4),
        "indice_tsai_wu_maximo": round(max_tw, 4),
        "indice_tsai_wu_estructural_p99": round(tw_p99, 4),
        # FoS que MANDA el veredicto: promedio en radio_critico_mm, fuera de los apoyos.
        "factor_seguridad_minimo": round(fos_pieza, 4),
        "factor_seguridad_estructural": round(fos_pieza, 4),
        # Por fases. Pared y piel: la pieza pierde su estructura. Relleno: primer daño interno.
        "factor_seguridad_paredes_pieles": round(fos_paredes, 4),
        "factor_seguridad_relleno": round(fos_relleno, 4),
        # Peor elemento fuera de los apoyos, sin promediar. Depende de la malla: orientativo.
        "factor_seguridad_pico_local": round(fos_pico, 4),
        # Zona pegada a los apoyos ideales: no manda, pero se informa (None = sin elementos).
        "factor_seguridad_zona_apoyos": None if fos_apoyo is None else round(fos_apoyo, 4),
        "radio_critico_mm": round(radio_critico, 3),
        "radio_apoyo_mm": round(radio_apoyo, 3),
        "factor_seguridad_saturado": fos_saturado,   # True => el valor real es ">= 15"
        "densidad_material_punto_critico": round(vf_critico, 3),
        "tension_von_mises_max_MPa": round(max_vm, 2),
        "tension_von_mises_estructural_p99_MPa": round(vm_p99, 2),
        "carga_rotura_estimada_N": round(fos_pieza * _carga_mag, 1),
        # Lo mismo por fases: la envolvente (pared y piel) deja de aguantar; el relleno empieza a dañarse
        "carga_rotura_paredes_pieles_N": round(fos_paredes * _carga_mag, 1),
        "carga_primer_dano_relleno_N": round(fos_relleno * _carga_mag, 1),
        "fuerza_exterior_para_rotura_por_Tsai_Wu": f"Multiply the applied load by {round(fos_pieza, 2)}"
    },
    "modelo": modelo_info,
    "caso_carga": caso_carga,
    "solver": solver_info,
    "estadisticas_campo": estadisticas_campo,
    "verificacion_equilibrio": verificacion_equilibrio,
    "analisis_punto_critico": {
        "coordenadas_xyz_mm": {
            "X": round(float(posicion_critica[0]), 2),
            "Y": round(float(posicion_critica[1]), 2),
            "Z": round(float(posicion_critica[2]), 2)
        },
        "valores_hashin_en_este_punto": {
            "hashin_rotura_hilo": round(val_h_fibra_critico, 4),
            "hashin_despegue_capas": round(val_h_matriz_critico, 4)
        },
        "diagnostico_forense": modo_fallo_predicho
    },
    "auditoria_uniones": auditoria_uniones,
    "alertas": list(avisos_preproceso) + ([] if material_calibrado else [AVISO_SIN_CALIBRAR])
}

# 8. Lógica de advertencias optimizada con telemetría espacial y uniones
x_c = reporte["analisis_punto_critico"]["coordenadas_xyz_mm"]["X"]
y_c = reporte["analisis_punto_critico"]["coordenadas_xyz_mm"]["Y"]
z_c = reporte["analisis_punto_critico"]["coordenadas_xyz_mm"]["Z"]

if avisos_patron:
    reporte["alertas"].append(f"WARNING (INFILL): {avisos_patron}")
_fid = modelo_info["fidelidad_malla"]
if _fid["desviacion_max_mm"] is not None and _fid["arista_objetivo_mm"]:
    _rel = _fid["desviacion_max_mm"] / _fid["arista_objetivo_mm"]
    _vol = _fid["volumen_malla_sobre_stl"]
    _texto = (f"the mesh departs up to {_fid['desviacion_max_mm']:.2f} mm from the STL "
              f"({100 * _rel:.0f} % of the element size"
              + (f"; volume {100 * (_vol - 1):+.1f} %" if _vol is not None else "") + ")")
    if _rel > 1.0 or (_vol is not None and abs(_vol - 1.0) > 0.02):
        reporte["alertas"].append(f"CRITICAL (MESH): {_texto}. The analysed geometry is not the STL: "
                                  f"details are lost or material is cut away. Use a finer mesh "
                                  f"or repair the STL; the result is not valid in that zone.")
    elif _rel > 0.5:
        reporte["alertas"].append(f"WARNING (MESH): {_texto}. Some details are finer than the mesh; if the "
                                  f"critical point falls on one of them, repeat with a finer mesh.")
if fos_paredes < 1.0:
    reporte["alertas"].append(
        f"CRITICAL (PART): failure expected at ({x_c}, {y_c}, {z_c}) mm. "
        f"The safety factor of walls and skins has dropped to {round(fos_paredes, 2)}."
    )
elif fos_relleno < 1.0:
    reporte["alertas"].append(
        f"WARNING (INFILL): at this load the infill starts to be damaged (FoS "
        f"{round(fos_relleno, 2)}), around ({x_c}, {y_c}, {z_c}) mm. Walls and skins hold "
        f"(FoS {round(fos_paredes, 2)}), but internal damage does not recover: increase the infill or "
        f"reduce the load if the part must carry it repeatedly."
    )
elif fos_pieza < 1.25:
    reporte["alertas"].append(
        f"WARNING (PART): high risk at ({x_c}, {y_c}, {z_c}) mm. "
        f"Safety factor {round(fos_pieza, 2)}: little margin against failure."
    )

# Concentrador más fino que el radio crítico: el promedio lo suaviza. Puede ser real (canto vivo).
if fos_pico < 0.5 * fos_pieza and fos_pico < 2.0:
    xp, yp, zp = (round(float(posicion_pico[0]), 1), round(float(posicion_pico[1]), 1),
                  round(float(posicion_pico[2]), 1))
    reporte["alertas"].append(
        f"NOTE (STRESS RAISER): at ({xp}, {yp}, {zp}) mm there is a local FoS of "
        f"{round(fos_pico, 2)}, against {round(fos_pieza, 2)} averaged over {radio_critico:.1f} mm. "
        f"If there is a sharp corner there, round it."
    )

# El promedio solo es fiable si los elementos son menores que el radio crítico. Medido en el
# gancho: con h = 1.4 radios el FoS sale un 30 % optimista respecto a la malla fina.
if voxel_size > 0.7 * radio_critico:
    # Lo que se ajusta es la arista de SUPERFICIE (mesh.surface_edge_mm); el tamaño medio de elemento
    # le es proporcional (0,6-0,7 veces). Se recomienda bajar la arista actual en la proporción que falta.
    _arista = float(_datos_meta["fidelidad_objetivo_mm"]) if "fidelidad_objetivo_mm" in _datos_meta.files else voxel_size / 0.65
    _sugerida = max(0.1, np.floor(10 * 0.9 * _arista * 0.7 * radio_critico / voxel_size) / 10)
    reporte["alertas"].append(
        f"WARNING (MESH): elements of {voxel_size:.2f} mm are coarse for the critical radius of "
        f"{radio_critico:.2f} mm. The FoS may be up to 30 % optimistic. Confirm it with a "
        f"finer mesh (mesh.level custom, mesh.surface_edge_mm ≈ {_sugerida:.1f}; now {_arista:.2f}) "
        f"or with mesh.check_convergence."
    )

# Piel en puente: es una hipótesis prudente (la piel impresa sobre el aire apenas trabaja) y puede
# pesar mucho. En un brazo de dron con un 23 % de piel en puente y relleno al 9 % el FoS pasaba de
# 3,1 a 1,4 con ella: el usuario tiene que saberlo para poder acotar.
_puente = float(_datos_meta["piel_en_puente"]) if "piel_en_puente" in _datos_meta.files else 0.0
if _puente > 0.10 and avanzado(config, "ley_puentes"):
    reporte["alertas"].append(
        f"WARNING (BRIDGED SKIN): {100 * _puente:.0f} % of the skin was printed over a gap and is counted as "
        f"carrying almost no load. This cautious assumption can lower the FoS a lot; to see the upper bound, "
        f"run again with print.bridge_skin off (advanced)."
    )

# Zona de apoyos: aquí el modelo es un empotramiento ideal, no la sujeción real.
if fos_apoyo is not None and fos_apoyo < fos_pieza and fos_apoyo < 2.0:
    reporte["alertas"].append(
        f"NOTE (SUPPORTS): within {radio_apoyo:.1f} mm of the supports the FoS drops to "
        f"{round(fos_apoyo, 2)}. The support is modelled as perfectly rigid, so this value is "
        f"not reliable; check how the part is really held."
    )

# Comprobamos si alguna unión ha fallado para añadirla a las alertas
for union in auditoria_uniones:
    if "FAILED" in union["estado"]:
        reporte["alertas"].append(
            f"CRITICAL (JOINT): the support '{union['anclaje']}' fails: {union['estado']}. {union['detalle']}"
        )

# 9. Escritura del archivo JSON final
output_report_path = config["archivos"]["output_report"]
with open(output_report_path, "w", encoding="utf-8") as outfile:
    json.dump(reporte, outfile, indent=4, ensure_ascii=False)

print(f"✓ Solve finished. Report saved to: {output_report_path}")