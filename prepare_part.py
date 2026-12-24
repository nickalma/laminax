"""
prepare_part.py  —  PASO 1 del pipeline LAMINAX
================================================
Prepara la pieza para simular:
  - GEOMETRÍA: malla tetraédrica conforme desde el STL (gmsh, método directo).
  - MATERIAL : mapa del G-code (infill/paredes/θ homogeneizados) ALINEADO (con
               rotación) y muestreado sobre los tets.
Escribe un caché (XDMF + npz) que lee el PASO 2 (solve.py).

Uso:  python prepare_part.py --config config.json
"""
import json
import os
import sys
import subprocess
import numpy as np
import paths  # noqa: F401  (carpeta de trabajo y caché JIT, antes que dolfinx)
from mpi4py import MPI

import ufl
import basix.ufl
from dolfinx import io, fem, mesh as dmesh

from material import campo_material_gcode, alinear_stl_a_gcode, capas_cordon, mapa_material
from case_cache import dir_cache, huella_caso, limpiar
from infill import clasificar_patron, detectar_patron, normalizar_patron


# Niveles de precisión de malla (1=borrador ... 6=máxima). El valor es el tamaño de elemento en la
# SUPERFICIE, EN MÚLTIPLOS DE LA ANCHURA DE CORDÓN del G-code (w). Tetgen gradúa el interior solo.
# El nivel 3 (2.5·w) iguala el radio crítico del FoS (ver failure.py): con elementos mayores el
# promedio se queda en un solo elemento y el FoS sale optimista (+30 % medido en el gancho con 7·w).
NIVELES_MALLA = {
    1: 7.0,    # borrador: FoS orientativo
    2: 4.0,
    3: 2.5,    # normal (por defecto)
    4: 2.0,
    5: 1.6,
    6: 1.25,   # máxima
}
TETS_POR_VOLUMEN = 8.0     # tets ~ k·V/s³ (cota medida): para no pedir al mallador una malla inviable
W_CORDON_FALLBACK = 0.45   # mm, si el G-code no permite estimar la anchura de cordón


def quitar_astillas(points, cells, fraccion=1e-3):
    """Quita los tetraedros casi planos de la superficie. Con el STL reparado, tetgen deja algunos
    de 1e-8 mm³ (mediana: 1 mm³): no aportan geometría, pero bloquean el solver iterativo aunque
    el material sea macizo. Solo se quitan los que tienen una cara libre, capa a capa, para no
    abrir huecos dentro de la pieza. Devuelve (points, cells, n_quitados, n_interiores_restantes)."""
    def volumenes(c):
        p = points[c]
        return np.abs(np.einsum('ij,ij->i', p[:, 1] - p[:, 0],
                                np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))) / 6.0
    limite = fraccion * float(np.median(volumenes(cells)))
    n0 = len(cells)
    while True:
        astilla = volumenes(cells) < limite
        if not astilla.any():
            break
        caras = np.sort(np.vstack([cells[:, [0, 1, 2]], cells[:, [0, 1, 3]],
                                   cells[:, [0, 2, 3]], cells[:, [1, 2, 3]]]), axis=1)
        _, inv, veces = np.unique(caras, axis=0, return_inverse=True, return_counts=True)
        libre = (veces[inv.ravel()] == 1).reshape(4, -1).any(axis=0)
        quitar = astilla & libre
        if not quitar.any():
            break
        cells = cells[~quitar]
    restantes = int((volumenes(cells) < limite).sum())
    n_quitados = n0 - len(cells)
    usados, cells = np.unique(cells, return_inverse=True)
    return points[usados], cells.reshape(-1, 4).astype(np.int64), n_quitados, restantes


def escala_a_impreso(dims_stl, dims_gcode):
    """Detecta un desajuste de ESCALA UNIFORME entre el STL y lo impreso (G-code).
    LAMINAX analiza la pieza REAL impresa, así que si el STL está a otra escala (p.ej.
    se redujo en el slicer, o unidades distintas) hay que escalar la
    geometría al tamaño impreso. Devuelve el factor (1.0 si no hay que escalar).
    Solo escala si la diferencia es UNIFORME en los 3 ejes (misma forma, otro tamaño);
    si es anisótropa, devuelve 1.0 (lo detecta luego el aviso de alineación: otra pieza)."""
    sdim = np.sort(np.asarray(dims_stl, float))
    gdim = np.sort(np.abs(np.asarray(dims_gcode, float)))
    if sdim.min() <= 1e-6 or gdim.min() <= 1e-6:
        return 1.0
    ratios = gdim / sdim
    if ratios.max() / ratios.min() < 1.06 and abs(ratios.mean() - 1.0) > 0.02:
        return float(ratios.mean())
    return 1.0


def mallar_stl(stl_path, surface_mm, bbox_gcode=None, carpeta="CACHE"):
    """STL -> malla tetraédrica dolfinx de CALIDAD.

    Los STL de CAD traen triángulos muy desiguales; mallarlos tal cual da tetraedros
    pésimos (degenerados, gigantes) que corrompen el cálculo. Por eso primero se LIMPIA la
    malla: 'mesher.py' (programa aparte) redibuja la superficie uniforme con pymeshlab y
    rellena con tetraedros de calidad con tetgen. Se ejecuta como subproceso a propósito
    (pymeshlab/tetgen chocan con dolfinx en el mismo proceso en Mac); aquí solo cargamos el
    resultado en dolfinx. surface_mm = tamaño de arista en la SUPERFICIE; el INTERIOR lo
    gradúa tetgen solo (más grueso hacia dentro), así que el infill homogeneizado sale grueso
    sin coste extra. Si bbox_gcode (dimensiones de lo impreso) revela otra escala, se ESCALA
    al tamaño real impreso. Devuelve (domain, h_final, escala_aplicada, calidad_malla, centro_de_escala)."""
    aqui = os.path.dirname(os.path.abspath(__file__))
    os.makedirs(carpeta, exist_ok=True)
    out = os.path.join(carpeta, "_malla.npz")
    if os.path.exists(out):
        os.remove(out)
    env = dict(os.environ, KMP_DUPLICATE_LIB_OK="TRUE")   # evita el choque de OpenMP en Mac
    cmd = [sys.executable, os.path.join(aqui, "mesher.py"), stl_path, str(surface_mm), out]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)

    # Reenviar al usuario los AVISOS del mallador (estanqueidad, conchas, calidad...)
    # AUNQUE el mallado tenga éxito; antes solo se veían si fallaba. Y capturar la línea
    # MESH_QUALITY (parseable) para persistirla en el caché y que checklist.py la lea
    # sin tener que re-mallar.
    calidad = {"min": None, "media": None, "pct_mala": None, "desv_max": None, "vol_rel": None, "objetivo": None}
    nombres = {"mean": "media", "poor_pct": "pct_mala", "max_dev": "desv_max", "target": "objetivo"}
    for linea in (r.stdout or "").splitlines():
        if linea.startswith("WARNING:"):
            print(f"   ⚠ {linea[len('WARNING:'):].strip()}")
        elif linea.startswith(("MESH_QUALITY", "FIDELITY")):
            for campo in linea.split()[1:]:
                k, _, v = campo.partition("=")
                k = nombres.get(k, k)
                if k in calidad:
                    try:
                        calidad[k] = float(v)
                    except ValueError:
                        pass
    if r.returncode != 0 or not os.path.exists(out):
        # Mensaje del mallador si lo dio ("MESH_ERROR: ..."), si no el volcado crudo.
        causa = next((l for l in (r.stdout or "").splitlines() if l.startswith("MESH_ERROR:")),
                     None)
        if causa:
            detalle = causa[len("MESH_ERROR:"):].strip()
        else:
            detalle = ((r.stderr or "") + (r.stdout or ""))[-1000:].strip() or \
                      f"the mesher ended with exit code {r.returncode} and gave no details."
        raise RuntimeError("The STL could not be meshed. " + detalle)

    if calidad["desv_max"] is not None:
        print(f"   Mesh fidelity: departs at most {calidad['desv_max']:.3f} mm from the STL"
              + (f", volume {100 * (calidad['vol_rel'] - 1):+.2f} %" if calidad["vol_rel"] == calidad["vol_rel"] else ""))
    d = np.load(out)
    points = d["points"].astype(np.float64)          # (N, 3)
    cells = d["cells"].astype(np.int64)              # (M, 4)
    points, cells, n_astillas, n_interiores = quitar_astillas(points, cells)
    if n_astillas or n_interiores:
        print(f"   Mesh clean-up: {n_astillas} nearly flat tetrahedra removed from the surface"
              + (f"; ⚠ {n_interiores} remain inside (the solver may struggle)"
                 if n_interiores else ""))

    # ESCALA al tamaño impreso si el STL viene a otra escala (uniforme)
    escala = 1.0
    ctr = points.mean(0)
    if bbox_gcode is not None:
        escala = escala_a_impreso(points.max(0) - points.min(0), bbox_gcode)
        if escala != 1.0:
            points = ctr + escala * (points - ctr)
            print(f"   ⚠ STL and print differ in scale: the STL was {1/escala:.2f}× the print. "
                  f"The geometry is SCALED to the real printed size (factor {escala:.3f}).")

    # Tamaño medio REAL de elemento: (volumen total / nº tets)^(1/3)
    p = points[cells]                                # (M, 4, 3)
    vol = np.abs(np.einsum('ij,ij->i', p[:, 1] - p[:, 0],
                           np.cross(p[:, 2] - p[:, 0], p[:, 3] - p[:, 0]))) / 6.0
    h_final = float((vol.sum() / max(len(cells), 1)) ** (1.0 / 3.0))

    # Construir la malla dolfinx directamente desde puntos + tetraedros
    c_el = basix.ufl.element("Lagrange", "tetrahedron", 1, shape=(3,))
    domain = dmesh.create_mesh(MPI.COMM_WORLD, cells, ufl.Mesh(c_el), points)
    domain.name = "mesh"
    return domain, h_final, escala, calidad, ctr


def muestrear_superficie_stl(stl_path, n=15000):
    """Muestrea uniformemente (ponderado por ÁREA) la superficie del STL. Es una nube
    mucho mejor para alinear que los nodos de la malla: los nodos tienen densidad
    desigual (paredes, esquinas, suelo) que SESGA el centroide/ejes y atasca al ICP.
    Las muestras de superficie casan con la distribución del material del G-code."""
    import pyvista as pv
    m = pv.read(stl_path).triangulate()
    v = m.points
    F = m.faces.reshape(-1, 4)[:, 1:]
    tri = v[F]
    area = 0.5 * np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    rng = np.random.default_rng(0)
    idx = rng.choice(len(F), n, p=area / area.sum())
    r1 = np.sqrt(rng.random(n)); r2 = rng.random(n)
    return ((1 - r1)[:, None] * tri[idx, 0] + (r1 * (1 - r2))[:, None] * tri[idx, 1]
            + (r1 * r2)[:, None] * tri[idx, 2])


def main():
    import argparse
    ap = argparse.ArgumentParser(description="LAMINAX - mesh the STL and read the material from the G-code")
    ap.add_argument("--config", default="config.json", help="Engine configuration (JSON)")
    args = ap.parse_args()
    with open(args.config) as f:
        config = json.load(f)

    gcode = config["archivos"]["input_gcode"]
    stl = config["archivos"]["input_stl"]
    # Parámetros de malla: bloque único "malla" (nuevo) o el viejo "malla_stl" (compat).
    par = {**config.get("malla", {}), **config.get("malla_stl", {})}
    res_mat = float(par.get("res_material_mm", 1.0))
    esc = float(par.get("escala_homogenizacion_mm", 3.0))
    # nivel_malla (1-6) = dial nuevo recomendado. objetivo_malla_mm = override manual EXPLÍCITO
    # (si está, manda y se usa malla UNIFORME al estilo viejo, byte-estable con configs antiguos).
    nivel = int(par.get("nivel_malla", 3))
    nivel = min(6, max(1, nivel))
    objetivo_override = par.get("objetivo_malla_mm", None)

    print("LAMINAX — preparing the part (mesh from the STL + material from the G-code)")
    cache = dir_cache(config, crear=True)

    # Mapa de material del G-code (PRIMERO: su tamaño nos dice la escala real impresa,
    # que la malla del STL debe respetar; y la anchura de cordón w para dimensionar la malla).
    # res_gcode_mm = paso al que se densifica la trayectoria del G-code. Por defecto 0.2 mm
    # (no se cambia: mantiene byte-estables los casos ya validados), pero en piezas GRANDES
    # densificar a 0.2 mm para rellenar una rejilla de material de 1.0 mm es tirar memoria:
    # un brazo de 242 mm genera 18,8 M de puntos (~5 GB). Subirlo a ~0.5-0.6 mm baja la RAM
    # varias veces sin perder fidelidad (el volumen depositado se conserva: se reparte entre
    # menos puntos, y la rejilla de material sigue siendo la que manda).
    scan_res = float(par.get("res_gcode_mm", 0.2))
    print(f"   Material from {os.path.basename(gcode)} (homogenisation {esc} mm"
          + (f", G-code step {scan_res} mm" if scan_res != 0.2 else "") + ")...")
    campo = campo_material_gcode(gcode, res_fondo=res_mat, scan_res=scan_res)
    # El G-code da CENTROS de cordón: la pieza real es un cordón más ancha, y la primera capa
    # arranca una altura de capa por debajo. Sin esto, una barra de 10 mm "medía" 9.6 mm y se
    # detectaba una escala falsa de 0.973 que le quitaba un 5 % de sección.
    bbox_gcode = (campo["part_max"] - campo["part_min"]
                  + np.array([campo.get("w_cordon") or W_CORDON_FALLBACK] * 2 + [campo.get("h_capa") or 0.0]))

    # Tamaño de elemento en superficie. Con override manual se usa tal cual; sin él se deriva
    # del nivel y la anchura de cordón del G-code. (El interior lo gradúa tetgen solo.)
    if objetivo_override is not None:
        surface_mm = float(objetivo_override)
        print(f"   STL: {os.path.basename(stl)}  |  mesh: surface edge {surface_mm:.2f} mm (set by hand)")
    else:
        w = campo.get("w_cordon") or W_CORDON_FALLBACK
        fuente_w = "G-code" if campo.get("w_cordon") else f"default {W_CORDON_FALLBACK}"
        surface_mm = NIVELES_MALLA[nivel] * w
        # Pieza grande: arista inicial acorde al presupuesto ANTES de mallar. Remallar después no
        # evita el pico de memoria de una primera malla de millones de elementos.
        _presup = int(par.get("presupuesto_tets", 150000))
        if _presup > 0:
            import pyvista as pv
            _vol = abs(pv.read(os.path.expanduser(stl)).triangulate().volume)
            surface_mm = max(surface_mm, (TETS_POR_VOLUMEN * _vol / _presup) ** (1.0 / 3.0))
        print(f"   STL: {os.path.basename(stl)}  |  mesh level {nivel}/6  (bead w={w:.2f} mm [{fuente_w}]): "
              f"surface edge ~{surface_mm:.2f} mm (interior graded by tetgen)")
    # REINTENTO CON MALLA MÁS FINA SI EL MALLADO FALLA.
    # Contraintuitivo pero medido: cuando tetgen se queja de auto-intersecciones
    # (`recoversubfaces`), muchas veces NO viene del STL sino del REMALLADO. Una arista grande
    # sobre detalles finos (brazos, nervios, paredes delgadas) colapsa la superficie sobre sí
    # misma. Caso real de un dron completo (151×151×21 mm): el STL traía 30 caras
    # auto-intersectadas; remallado a 3.2 mm subían a 165 y tetgen se caía, mientras que a
    # 1.5 mm bajaban a 24 y mallaba sin problema. Por eso, si falla, se AFINA (×0.6) en vez de
    # rendirse. `afinado` desactiva luego el presupuesto: no tiene sentido volver a engordar la
    # arista justo hasta donde acabamos de comprobar que rompe.
    afinado = False
    for intento in range(3):
        try:
            domain, h_final, escala, calidad_malla, ctr_escala = mallar_stl(os.path.expanduser(stl), surface_mm, carpeta=cache,
                                                 bbox_gcode=bbox_gcode)
            break
        except RuntimeError as e:
            if intento == 2:
                raise RuntimeError(
                    f"{e}\n   → The mesh was already refined automatically down to "
                    f"{surface_mm:.2f} mm without success. Repair the STL in your CAD (self-intersections) "
                    f"or try an even smaller mesh.surface_edge_mm.")
            surface_mm *= 0.6
            afinado = True
            print(f"   ⚠ meshing failed with that edge size; retrying FINER "
                  f"({surface_mm:.2f} mm). Usually it is the remeshing, not the STL: a large edge "
                  f"over fine details creates self-intersections that tetgen rejects.")
    ncel = domain.topology.index_map(3).size_local

    # PRESUPUESTO DE TETRAEDROS (control de coste real).
    # `nivel_malla` fija el tamaño de elemento como múltiplo de la ANCHURA DE CORDÓN, que es una
    # magnitud de impresión (~0.4 mm) y NO sabe nada del tamaño de la pieza: el mismo nivel da
    # 4 mm de arista tanto en un perfil de 15 mm como en un brazo de 242 mm, y en el grande la
    # malla se dispara (medido: 374.000 tets y ~5 GB de RAM en un caso que se resuelve igual de
    # bien con 60.000). Aquí se mide lo que ha salido y, si supera el presupuesto, se re-malla UNA
    # vez con la arista engordada por (n/presupuesto)^(1/3) (relación volumen-arista).
    # No se aplica con `objetivo_malla_mm` explícito: ahí manda el usuario (y lo usa
    # convergence.py para forzar tamaños concretos).
    # Margen del 25%: re-mallar por un exceso pequeño cuesta más de lo que ahorra.
    presupuesto = int(par.get("presupuesto_tets", 150000))
    if objetivo_override is None and not afinado and presupuesto > 0 and ncel > 1.25 * presupuesto:
        factor = (ncel / float(presupuesto)) ** (1.0 / 3.0)
        surface_nuevo = surface_mm * factor
        print(f"   ⚠ the mesh came out with {ncel:,} tetrahedra (limit {presupuesto:,}): "
              f"remeshing with edge {surface_mm:.2f} → {surface_nuevo:.2f} mm to save memory. "
              f"Raise mesh.max_elements if you really want it finer.")
        surface_mm = surface_nuevo
        domain, h_final, escala, calidad_malla, ctr_escala = mallar_stl(os.path.expanduser(stl), surface_mm, carpeta=cache,
                                             bbox_gcode=bbox_gcode)
        ncel = domain.topology.index_map(3).size_local
    print(f"   -> tetrahedral mesh: {ncel} tetrahedra (element size ~{h_final:.2f} mm)")
    _mn, _mx = domain.geometry.x.min(axis=0), domain.geometry.x.max(axis=0)
    print(f"   -> mesh bounding box (as printed; supports and loads use STL coordinates): "
          f"X[{_mn[0]:.1f}, {_mx[0]:.1f}]  Y[{_mn[1]:.1f}, {_mx[1]:.1f}]  Z[{_mn[2]:.1f}, {_mx[2]:.1f}] mm")

    # ALINEACIÓN ROBUSTA STL <-> G-code (centroide + ejes principales, CON ROTACIÓN).
    # Imprescindible: quien lamina coloca/gira la pieza en la cama como sea; una simple
    # traslación no basta. Esto recupera la rotación real (validado a 1e-15).
    W = fem.functionspace(domain, ("DG", 0))
    centroides = W.tabulate_dof_coordinates()          # marco STL
    S_superficie = muestrear_superficie_stl(os.path.expanduser(stl))
    if abs(escala - 1.0) > 1e-6:        # escalar las muestras EXACTAMENTE igual que la malla
        S_superficie = ctr_escala + escala * (S_superficie - ctr_escala)
    # Override manual opcional: si el usuario sabe cómo colocó la pieza (giro en Z),
    # lo fija con malla_stl.rotacion_z_deg y nos saltamos la detección automática.
    rot_z = par.get("rotacion_z_deg", None)
    override_R = None
    if rot_z is not None:
        a = np.deg2rad(float(rot_z))
        ca_, sa_ = np.cos(a), np.sin(a)
        override_R = np.array([[ca_, -sa_, 0.0], [sa_, ca_, 0.0], [0.0, 0.0, 1.0]])
        print(f"   (alignment: Z rotation set by hand = {rot_z}°)")
    R, t, err, ambiguo = alinear_stl_a_gcode(S_superficie, campo["part_points"], override_R=override_R)
    ang = np.rad2deg(np.arctan2(R[1, 0], R[0, 0]))
    desviacion = float(np.rad2deg(np.arccos(np.clip((np.trace(R) - 1.0) / 2.0, -1.0, 1.0))))

    # Opción "orientar_como_impresion": re-orienta la malla a la orientación de IMPRESIÓN (la del
    # slicer), de modo que las CC se definan con caras limpias (X_max, etc.) en el marco que el
    # usuario ve. ÚTIL solo si el STL se modeló girado respecto a como se imprime. Por defecto OFF:
    # la malla se queda en el marco del STL (no se toca nada de lo ya configurado). Tras re-orientar,
    # el mapeo malla->G-code es una simple traslación (matemática: girar sobre el centro c).
    c_orient = np.zeros(3)
    if bool(par.get("orientar_como_impresion", False)):
        c = domain.geometry.x.mean(axis=0)
        c_orient = c.copy()
        domain.geometry.x[:] = (R @ (domain.geometry.x - c).T).T + c
        centroides = W.tabulate_dof_coordinates()       # recomputar tras re-orientar
        al_gcode = lambda X: X + (R @ c + t - c)
        _mn, _mx = domain.geometry.x.min(axis=0), domain.geometry.x.max(axis=0)
        print(f"   Mesh REORIENTED to the print position (boundary conditions refer to this box): "
              f"X[{_mn[0]:.1f}, {_mx[0]:.1f}]  Y[{_mn[1]:.1f}, {_mx[1]:.1f}]  Z[{_mn[2]:.1f}, {_mx[2]:.1f}] mm")
    else:
        al_gcode = lambda X: (R @ X.T).T + t             # marco STL (la malla NO se mueve)
        if desviacion > 15.0:
            print(f"   ℹ The STL is ROTATED {desviacion:.0f}° from the print: its faces are not aligned with "
                  f"the box above. To work in the slicer orientation, set geometry.orient_as_printed.")
    print(f"   STL→G-code alignment: rotation {desviacion:.1f}° (Z {ang:.1f}°), mean error {err:.2f} mm")
    if err > 2.0:
        print(f"   ⚠ High alignment error ({err:.2f} mm): are they the same part? "
              f"Scaled or mirrored? The material may be mapped wrongly; check the report renders.")
    # AMBIGÜEDAD DE ORIENTACIÓN (fallo silencioso): si varias orientaciones ortogonales
    # encajan la FORMA igual de bien (típico en piezas casi simétricas: secciones cuadradas,
    # placas), la geometría NO basta para fijar el giro. Aunque el error sea bajo, el MATERIAL
    # (dirección del infill/paredes, θ) puede quedar girado respecto a la realidad. Antes solo
    # se avisaba si además el ajuste era flojo -> se colaba en silencio. Ahora se avisa siempre
    # que el ICP detecte ambigüedad REAL (varias orientaciones empatan tras pulir), que es el
    # caso de simetría auténtica; un bbox cuadrado con forma asimétrica NO la dispara (el ICP
    # lo resuelve), así que no genera ruido en piezas como el hanger.
    if ambiguo:
        print(f"   ⚠ AMBIGUOUS ORIENTATION: several orientations fit the SHAPE equally well "
              f"(almost symmetric part). The fit is {'good' if err < 1.5 else 'poor'} "
              f"({err:.2f} mm), but the geometry does not fix the rotation uniquely and the MATERIAL "
              f"direction (infill/θ) could end up rotated. CHECK the material view; if it is wrong, "
              f"set geometry.rotation_z_deg.")

    # Ángulo de la celda de relleno en el marco de la malla: R lleva malla -> G-code.
    _R_malla = np.eye(3) if bool(par.get("orientar_como_impresion", False)) else R
    al_gcode_angulo = campo["theta_relleno"] - float(np.arctan2(_R_malla[1, 0], _R_malla[0, 0]))

    # MATERIAL: fracciones del volumen depositado, promediadas en cada tetraedro (centroide + 4
    # puntos hacia los vértices). El modelo constitutivo vive en el solver.
    w_mat = campo.get("w_cordon") or W_CORDON_FALLBACK
    h_mat = campo.get("h_capa") or 0.2
    verts = domain.geometry.x
    tets = domain.geometry.dofmap
    res_campo = par.get("res_campo_mm", None)
    # Patrón: el que declara el G-code o, si no, el deducido de las trayectorias (fija la ventana
    # con la que se mide la densidad del relleno).
    patron_gcode = str(detectar_patron(gcode) or "")
    patron_deducido = str(clasificar_patron(campo["puntos_pieza"])[0] or "")
    celda_relleno = normalizar_patron(patron_gcode)[0] or normalizar_patron(patron_deducido)[0]
    muestrear, info_mat = mapa_material(campo["puntos_pieza"], al_gcode(verts), tets, w_mat, h_mat,
                                        celda_relleno=celda_relleno,
                                        soportes=campo.get("puntos_soporte"), config=config,
                                        escala_homogenizacion_mm=esc,
                                        res_mm=float(res_campo) if res_campo else None,
                                        max_celdas=int(par.get("max_celdas_campo", 16_000_000)))
    centros = verts[tets].mean(axis=1)
    if centros.shape[0] != centroides.shape[0] or not np.allclose(centros, centroides, atol=1e-8):
        raise RuntimeError("The tetrahedron order does not match the DG0 data.")
    muestras = [muestrear(al_gcode(centros))]
    for i in range(4):
        muestras.append(muestrear(al_gcode(0.5 * (centros + verts[tets[:, i]]))))
    a_wall, a_skin, a_infill, a_skin_util = [np.mean([m[k] for m in muestras], axis=0) for k in range(4)]
    print(f"   Material: {100*info_mat['densidad_pieza']:.1f}% of the part volume deposited "
          f"| infill density {100*info_mat['rho_relleno']:.1f}% "
          f"(window {info_mat['ventana_relleno_mm']:.1f} mm, grid {info_mat['res_mm']:.2f} mm)")
    if info_mat["piel_en_puente"] > 0.005:
        print(f"   Bridging: {100*info_mat['piel_en_puente']:.1f}% of the skin was printed with nothing below "
              f"and counts as skin that carries no load")
    if info_mat["densidad_pieza"] > 1.15:
        print(f"   ⚠ More material is deposited than the part volume: check the flow, the "
              f"filament diameter, or that the STL and G-code are the same part.")

    def interp_lineal(field):
        # Fuera de los centros de celda (la franja exterior de ~media celda) se extrapola: rellenar
        # con 0 daba dirección 0° a todo el borde de la pieza, justo donde la tensión es máxima.
        from scipy.interpolate import RegularGridInterpolator
        cx, cy, cz = campo["ejes"]
        return RegularGridInterpolator((cx, cy, cz), field.reshape(campo["shape"]), method="linear",
                                       bounds_error=False, fill_value=None)(al_gcode(centroides))

    vf_wall = fem.Function(W, name="vf_wall");   vf_wall.x.array[:] = a_wall
    vf_skin = fem.Function(W, name="vf_skin");   vf_skin.x.array[:] = a_skin
    vf_infill = fem.Function(W, name="vf_infill"); vf_infill.x.array[:] = a_infill
    # Dos capas de cordón por elemento (pieles alternas = laminado ±θ): ver material.capas_cordon
    th_a, th_b = capas_cordon(*(interp_lineal(campo[k]) for k in ("s2", "c2", "s4", "c4", "n_dir")))
    theta = fem.Function(W, name="theta_func");  theta.x.array[:] = th_a
    theta_b = fem.Function(W, name="theta_func_b");  theta_b.x.array[:] = th_b
    for fn in (vf_wall, vf_skin, vf_infill, theta, theta_b):
        fn.x.scatter_forward()

    with io.XDMFFile(MPI.COMM_WORLD, os.path.join(cache, "geometria_laminada.xdmf"), "w") as xdmf:
        xdmf.write_mesh(domain)
        xdmf.write_function(vf_wall)
        xdmf.write_function(vf_skin)
        xdmf.write_function(vf_infill)
        xdmf.write_function(theta)

    coords_cache = W.tabulate_dof_coordinates()
    # Metadatos de preparación (para el informe del PASO 3): tamaño y nº de malla,
    # y la calidad de la alineación STL<->G-code. Se imprimían pero no se guardaban.
    bbox_pieza = (campo["part_max"] - campo["part_min"]).astype(float)
    np.savez(os.path.join(cache, "funciones_datos.npz"),
             coords=coords_cache,
             vf_wall=vf_wall.x.array, vf_skin=vf_skin.x.array,
             vf_infill=vf_infill.x.array, theta_func=theta.x.array, theta_func_b=theta_b.x.array,
             calidad_piel=np.clip(a_skin_util / np.maximum(a_skin, 1e-6), 0.0, 1.0),
             voxel_size_usado=float(h_final), scan_res_usado=float(res_mat),
             huella_caso=huella_caso(config),
             escala_stl=float(escala), ctr_escala=ctr_escala,
             R_orientacion=R if bool(par.get("orientar_como_impresion", False)) else np.eye(3),
             c_orientacion=c_orient,
             densidad_pieza=float(info_mat["densidad_pieza"]),
             w_cordon=float(w_mat),
             theta_relleno=float(al_gcode_angulo),
             patron_gcode=patron_gcode,
             patron_deducido=patron_deducido,
             rho_relleno=float(info_mat["rho_relleno"]),
             piel_en_puente=float(info_mat.get("piel_en_puente", 0.0)),
             n_tetraedros=int(ncel), align_ang_deg=float(ang), align_err_mm=float(err),
             align_ambiguo=int(bool(ambiguo)), escala_homog_mm=float(esc),
             bbox_pieza_mm=bbox_pieza,
             calidad_malla_min=calidad_malla["min"] if calidad_malla["min"] is not None else np.nan,
             calidad_malla_media=calidad_malla["media"] if calidad_malla["media"] is not None else np.nan,
             calidad_malla_pct_mala=calidad_malla["pct_mala"] if calidad_malla["pct_mala"] is not None else np.nan,
             # Fidelidad de la malla respecto al STL, en mm de la pieza impresa (mallador.fidelidad)
             fidelidad_desv_mm=(calidad_malla["desv_max"] * escala) if calidad_malla["desv_max"] is not None else np.nan,
             fidelidad_vol_rel=calidad_malla["vol_rel"] if calidad_malla["vol_rel"] is not None else np.nan,
             fidelidad_objetivo_mm=(calidad_malla["objetivo"] * escala) if calidad_malla["objetivo"] is not None else np.nan)

    # Malla para el visor de la interfaz, en el marco del STL.
    from web_export import calidad_tets, campos_material, escribir
    from regions import MarcoSTL
    marco = MarcoSTL.desde_dict({"escala_stl": float(escala), "ctr_escala": ctr_escala,
                                 "R_orientacion": R if bool(par.get("orientar_como_impresion", False)) else np.eye(3),
                                 "c_orientacion": c_orient})
    calidad = calidad_tets(verts, tets)
    escribir(os.path.join(cache, "malla_web.bin"), marco.puntos(verts), tets,
             campos_material(vf_wall.x.array, vf_skin.x.array, vf_infill.x.array, theta.x.array)
             + [{"id": "calidad", "nombre": "Element quality", "grupo": "Mesh", "unidad": "",
                 "donde": "celda", "datos": calidad}],
             meta={"n_tets": int(ncel), "h_mm": float(h_final), "arista_superficie_mm": float(surface_mm),
                   "nivel": None if objetivo_override is not None else nivel,
                   "orden_elemento": int(par.get("orden_elemento", 2)),
                   "calidad_min": float(calidad.min()), "calidad_media": float(calidad.mean()),
                   "pct_calidad_baja": float(100 * np.mean(calidad < 0.2)),
                   "escala_stl": float(escala), "alineacion_mm": float(err), "alineacion_deg": float(ang),
                   "alineacion_ambigua": bool(ambiguo), "densidad_pieza": float(info_mat["densidad_pieza"]),
                   "rho_relleno": float(info_mat["rho_relleno"]), "w_cordon_mm": float(w_mat)})

    limpiar(conservar=cache)
    print(f"✓ Part prepared: {ncel} tetrahedra.")


if __name__ == "__main__":
    main()
