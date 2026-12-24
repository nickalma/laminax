"""
mesher.py  —  Convierte un STL en una malla de tetraedros fiel a la geometría
===============================================================================
Los STL de CAD vienen con triángulos muy desiguales (larguísimos en las caras planas, diminutos en
los detalles) y a veces sucios. tetgen necesita una superficie cerrada, de triángulos parejos y sin
caras que se corten. El camino es:

  1) pymeshlab repara y subdivide las aristas largas.
  2) Se remalla la superficie al tamaño objetivo con varias ESTRATEGIAS. Remallar puede crear caras
     que se cortan entre sí; cuál lo hace depende de la pieza, así que se prueban en orden.
  3) tetgen rellena el volumen en un PROCESO HIJO: con una superficie mala no da error, muere con
     violación de segmento, y así no arrastra al mallador. Si no hay más remedio se repara con
     MeshFix, que cierra la superficie pero puede recortar material.
  4) Se mide la FIDELIDAD de cada malla respecto al STL original (desviación máxima en los dos
     sentidos y volumen) y se entrega la más fiel. Una malla que no reproduce el STL no pasa en
     silencio: la reparación de emergencia dejó una vez una muesca de 0,46 mm en un borde recto, y
     esa muesca, no la pieza, decidía el factor de seguridad.

Se ejecuta como programa aparte (pymeshlab y tetgen chocan con dolfinx en el mismo proceso en Mac).

Protocolo de salida (lo lee prepare_part.py):
  - Líneas "WARNING: ..." -> se reenvían al usuario.
  - "MESH_QUALITY min=.. mean=.. poor_pct=.." y "FIDELITY max_dev=<mm> vol_rel=<malla/STL>
    target=<mm>" -> se guardan con el caso.
  - Última línea "MESH_OK ..." -> éxito. Si no se puede: "MESH_ERROR: <causa>" y código 1.

Uso:  python mesher.py  entrada.stl  objetivo_mm  salida.npz
"""
import os
import subprocess
import sys
import numpy as np


def _aviso(msg):
    print(f"WARNING: {msg}", flush=True)


def _pymeshlab():
    """Importa pymeshlab. En Linux sus complementos piden libOpenGL.so.0, que está en el entorno de conda
    pero no donde pymeshlab (instalado con pip) la busca: se carga antes por su ruta."""
    if sys.platform.startswith("linux"):
        import ctypes
        ruta = os.path.join(sys.prefix, "lib", "libOpenGL.so.0")
        if os.path.exists(ruta):
            ctypes.CDLL(ruta, mode=ctypes.RTLD_GLOBAL)
    try:
        import pymeshlab
        pymeshlab.MeshSet()
    except Exception as e:
        print(f"MESH_ERROR: pymeshlab does not work in this environment ({type(e).__name__}: {str(e)[-200:]}). "
              "On Linux, install the OpenGL library (sudo apt install libopengl0).", flush=True)
        sys.exit(1)
    return pymeshlab


def _preparar_superficie(stl_in, objetivo, salida):
    """Repara el STL y deja dos puntos de partida para remallar: tal cual y con las aristas largas
    subdivididas. Devuelve (ruta sin subdividir, ruta subdividida, puntos de muestra de la superficie
    original para medir la fidelidad)."""
    ml = _pymeshlab()
    ms = ml.MeshSet()
    ms.load_new_mesh(stl_in)
    if ms.current_mesh().face_number() == 0:
        print("MESH_ERROR: the STL has no faces (empty or corrupt file?).", flush=True)
        sys.exit(1)
    # Reparación tolerante (cada paso es opcional: no todas las versiones traen todo)
    for filtro in ("meshing_remove_duplicate_vertices", "meshing_remove_duplicate_faces",
                   "meshing_remove_unreferenced_vertices", "meshing_remove_null_faces",
                   "meshing_repair_non_manifold_edges", "meshing_repair_non_manifold_vertices",
                   "meshing_remove_self_intersecting_faces"):
        _intenta(ms, filtro)
    sin_subdividir = salida + ".pre.ply"
    ms.save_current_mesh(sin_subdividir)
    # Aristas <= 2·objetivo. Desde triángulos de 80 mm de largo por décimas de ancho (una probeta), el
    # remallado isótropo no converge: dejaba aristas de 0,01 a 3,4 mm para un objetivo de 0,7 y 142
    # caras que se cortan. Subdividiendo antes sale limpio (aspecto máximo 2,6, volumen exacto).
    _intenta(ms, "meshing_surface_subdivision_midpoint", iterations=14, threshold=ml.PureValue(2.0 * objetivo))
    subdividida = salida + ".base.ply"
    ms.save_current_mesh(subdividida)
    return sin_subdividir, subdividida, ms.current_mesh().vertex_matrix().copy()


# Estrategias de remallado, en orden: (partir de la superficie subdividida, factor sobre el objetivo,
# iteraciones). La segunda es la que se usaba siempre antes; hay piezas en las que es la que sale limpia.
# La quinta ata el remallado a la superficie original (checksurfdist): en un STL de astillas (un tope
# de puerta: 1615 de 1800 triángulos con aspecto > 10) las subdivididas redondeaban el filo 0,86 mm y
# la segunda, fiel, dejaba triángulos de aspecto 44 y un 1,5 % de tetraedros degenerados con los que
# el solver no convergía; esta sale fiel (0,18 mm) y limpia (0,2 %).
ESTRATEGIAS = ((True, 1.0, 8), (False, 1.0, 6), (True, 0.93, 10), (True, 1.07, 10), (True, 1.0, 8, 0.15))
# Malla aceptable: fiel a la forma Y con pocos tetraedros malos (jacobiano escalado < 0,1). En las piezas
# reales probadas salen 0,1-0,4 %; por encima de esto el solver iterativo empieza a no converger.
MAX_PCT_MALOS = 0.5


def _pct_malos(grid):
    try:
        try:
            sj = np.asarray(grid.cell_quality("scaled_jacobian").cell_data["scaled_jacobian"])
        except Exception:
            sj = np.asarray(grid.compute_cell_quality(quality_measure="scaled_jacobian").cell_data["CellQuality"])
        return 100.0 * float((sj < 0.1).mean())
    except Exception:
        return 0.0


def _remallar(origen, longitud, iteraciones, destino, distancia_max=None):
    """Remallado isótropo. Devuelve cuántas caras se cortan entre sí en el resultado.
    `distancia_max` (mm) ata los vértices a la superficie original."""
    ml = _pymeshlab()
    ms = ml.MeshSet()
    ms.load_new_mesh(origen)
    extra = ({"checksurfdist": True, "maxsurfdist": ml.PureValue(distancia_max)} if distancia_max else {})
    ms.meshing_isotropic_explicit_remeshing(targetlen=ml.PureValue(longitud), iterations=iteraciones, **extra)
    cortes = _caras_que_se_cortan(ms)
    ms.save_current_mesh(destino)
    return cortes


def _intenta(ms, nombre, **kw):
    try:
        getattr(ms, nombre)(**kw)
        return True
    except Exception:
        return False


def _caras_que_se_cortan(ms):
    try:
        ms.compute_selection_by_self_intersections_per_face()
        return int(ms.current_mesh().selected_face_number())
    except Exception:
        return 0


def fidelidad(grid, stl_in, muestras):
    """Cuánto se aparta la malla de volumen del STL: (desviación máxima en mm, volumen relativo).

    Se mide en los dos sentidos: de la piel de la malla al STL (material que sobra o detalles
    inventados) y del STL a la piel de la malla (material que falta: muescas, esquinas comidas).
    Remallar y reparar son pasos que pueden cambiar la geometría; sin esta medida no se sabe."""
    import pyvista as pv
    piel = grid.extract_surface().triangulate()
    orig = pv.read(stl_in).triangulate().clean()
    d1 = np.abs(piel.compute_implicit_distance(orig)["implicit_distance"])
    d2 = np.abs(pv.PolyData(np.asarray(muestras, float)).compute_implicit_distance(piel)["implicit_distance"])
    vol_rel = float("nan")
    if orig.n_open_edges == 0 and abs(orig.volume) > 0:
        vol_rel = float(grid.compute_cell_sizes(length=False, area=False)["Volume"].sum() / abs(orig.volume))
    return float(max(d1.max(), d2.max())), vol_rel


def _asegurar_concha_unica_y_estanca(surf, objetivo):
    """Devuelve una superficie de UNA concha y, a ser posible, estanca. Avisa de lo que
    encuentra (varias conchas, agujeros) para que el usuario sepa qué se asumió."""
    import pyvista as pv

    # ¿Varias conchas sueltas? -> nos quedamos con la mayor (el cuerpo principal)
    try:
        etiquetada = surf.connectivity("all")
        region = np.asarray(etiquetada.cell_data.get("RegionId"))
        if region is not None and region.size and int(region.max()) > 0:
            n_reg = int(region.max()) + 1
            _aviso(f"the STL has {n_reg} separate bodies/shells; the largest is kept "
                   f"(check it is the part you want to analyse).")
            surf = surf.connectivity("largest").extract_surface().triangulate().clean()
    except Exception:
        pass

    # ¿Estanca? -> intentar cerrar agujeros
    try:
        if surf.n_open_edges > 0:
            cerrada = surf.fill_holes(3.0 * objetivo).clean()
            if cerrada.n_open_edges == 0:
                surf = cerrada
            else:
                surf = cerrada
                _aviso(f"the STL is NOT watertight ({surf.n_open_edges} open edges remain "
                       f"after trying to close it); the mesh may be incomplete. "
                       f"Repair the STL in your CAD or slicer.")
    except Exception:
        _aviso("could not check or close the STL surface; continuing, but watch the result.")
    return surf


def _reparar_para_tetgen(surf):
    """Repara la superficie para que tetgen la acepte: estanca y SIN auto-intersecciones
    según los predicados EXACTOS de tetgen (más estrictos que los de pymeshlab; un remallado
    isótropo puede reintroducir auto-intersecciones en features finos que pymeshlab da por
    buenas pero tetgen rechaza). Usa MeshFix (pymeshfix), la herramienta de referencia para
    producir mallas listas para tetraedralizar. Devuelve la superficie reparada o None."""
    try:
        import pymeshfix
    except Exception:
        return None
    try:
        mf = pymeshfix.MeshFix(surf.triangulate())
        mf.repair(remove_smallest_components=False)   # no tirar trozos: conservar la pieza
        fixed = mf.mesh.clean()
        return fixed if fixed.n_cells > 0 else None
    except Exception:
        return None


def _intentar_tetgen(surf):
    """Intenta tetraedralizar con calidad decreciente. Devuelve (grid, intento) o (None, error)."""
    import tetgen
    intentos = [
        dict(order=1, mindihedral=20, minratio=1.4),   # calidad alta (preferida)
        dict(order=1, mindihedral=10, minratio=1.8),   # más tolerante
        dict(order=1, mindihedral=5,  minratio=2.0),   # solo Delaunay con calidad mínima
    ]
    ultimo_error = None
    for i, kw in enumerate(intentos):
        try:
            tet = tetgen.TetGen(surf.copy())
            tet.tetrahedralize(**kw)
            grid = tet.grid
            if grid is None or grid.n_cells == 0:
                raise RuntimeError("tetgen returned an empty mesh")
            return grid, i
        except Exception as e:
            ultimo_error = e
    return None, ultimo_error


def _reportar_calidad(grid):
    """Calidad de la malla (jacobiano escalado: -1 invertido, 0 degenerado, 1 perfecto).
    SIEMPRE emite una línea "MESH_QUALITY ..." parseable (la lee prepare_part.py y la
    persiste en el caché para que checklist.py pueda comprobarla sin tener que re-mallar).
    Además avisa al usuario si hay tets pobres."""
    try:
        try:
            q = grid.cell_quality("scaled_jacobian")        # pyvista nuevo
            sj = np.asarray(q.cell_data["scaled_jacobian"])
        except Exception:
            q = grid.compute_cell_quality(quality_measure="scaled_jacobian")  # pyvista viejo
            sj = np.asarray(q.cell_data["CellQuality"])
        malos = int((sj < 0.1).sum())
        pct_mala = 100.0 * malos / max(len(sj), 1)
        print(f"MESH_QUALITY min={sj.min():.4f} mean={sj.mean():.4f} poor_pct={pct_mala:.2f}",
              flush=True)
        if malos > 0:
            _aviso(f"mesh quality: scaled Jacobian min={sj.min():.2f} mean={sj.mean():.2f}; "
                   f"poor tetrahedra (<0.1): {malos} of {len(sj)} ({pct_mala:.1f}%).")
    except Exception:
        pass


def _hijo_tetgen(ruta, objetivo, salida, con_meshfix):
    """Proceso hijo: superficie -> tetraedros. Puede morir por señal sin tumbar al mallador."""
    import pyvista as pv
    surf = pv.read(ruta).triangulate().clean()
    if surf.n_points == 0 or surf.n_cells == 0:
        sys.exit(1)
    surf = _asegurar_concha_unica_y_estanca(surf, objetivo)
    if con_meshfix:
        surf = _reparar_para_tetgen(surf)
        if surf is None:
            sys.exit(1)
    grid, info = _intentar_tetgen(surf)
    if grid is None:
        print(f"DETAIL: {info}", flush=True)
        sys.exit(1)
    if info > 0:
        _aviso(f"tetgen needed more tolerant settings (attempt {info + 1}); mesh quality "
               f"may be slightly lower.")
    np.savez(salida, points=grid.points.astype(np.float64),
             cells=grid.cells_dict[pv.CellType.TETRA].astype(np.int64))


def _rellenar(ruta, objetivo, salida, con_meshfix):
    """Lanza el hijo. Devuelve (puntos, tetraedros, avisos) o None si no hay malla."""
    if os.path.exists(salida):
        os.remove(salida)
    ruta, salida = os.path.abspath(ruta), os.path.abspath(salida)
    cmd = [sys.executable, os.path.abspath(__file__), "--tetgen", ruta, str(objetivo), salida]
    # tetgen deja _skipped.face/.node en la carpeta actual: que sea la de trabajo, nunca la del usuario
    carpeta = os.path.dirname(salida)
    r = subprocess.run(cmd + (["--meshfix"] if con_meshfix else []), capture_output=True, text=True, cwd=carpeta)
    for f in ("_skipped.face", "_skipped.node"):
        if os.path.exists(os.path.join(carpeta, f)):
            os.remove(os.path.join(carpeta, f))
    if r.returncode != 0 or not os.path.exists(salida):
        return None
    d = np.load(salida)
    avisos = [l for l in (r.stdout or "").splitlines() if l.startswith("WARNING:")]
    return d["points"], d["cells"], avisos


def main():
    if len(sys.argv) >= 5 and sys.argv[1] == "--tetgen":
        return _hijo_tetgen(sys.argv[2], float(sys.argv[3]), sys.argv[4], "--meshfix" in sys.argv[5:])
    if len(sys.argv) < 4:
        print("MESH_ERROR: usage: python mesher.py input.stl surface_mm output.npz", flush=True)
        sys.exit(1)
    stl_in, objetivo, salida = sys.argv[1], float(sys.argv[2]), sys.argv[3]
    import pyvista as pv

    sin_subdividir, subdividida, muestras = _preparar_superficie(stl_in, objetivo, salida)
    # Hasta aquí se acepta sin buscar más: achaflanar una arista viva al remallar mueve la superficie
    # ~0,1-0,3 del tamaño de elemento. Una muesca o una pared comida, más.
    tolerancia = 0.35 * objetivo
    mejor = None          # (clave de orden, volumen relativo, puntos, tetraedros, avisos, etiqueta)
    con_cortes = []

    def probar(ruta, con_meshfix, etiqueta):
        nonlocal mejor
        r = _rellenar(ruta, objetivo, salida + ".tet.npz", con_meshfix)
        if r is None:
            return False
        puntos, tets, avisos = r
        grid = pv.UnstructuredGrid({pv.CellType.TETRA: tets}, puntos)
        try:
            desv, vol_rel = fidelidad(grid, stl_in, muestras)
        except Exception:
            desv, vol_rel = float("inf"), float("nan")
        if con_meshfix:
            avisos = avisos + ["WARNING: the surface was repaired with MeshFix before filling the "
                               "volume; check the mesh fidelity."]
        malos = _pct_malos(grid)
        fiel, limpia = desv <= tolerancia, malos <= MAX_PCT_MALOS
        # Orden de preferencia: fiel y limpia > fiel > la que menos se separa
        clave = (0 if fiel and limpia else 1 if fiel else 2, malos if fiel else desv)
        if mejor is None or clave < mejor[0]:
            mejor = (clave, vol_rel, puntos, tets, avisos, etiqueta, desv)
        return fiel and limpia

    hecho = False
    for k, (subdividir, factor, iteraciones, *atar) in enumerate(ESTRATEGIAS):
        ruta = f"{salida}.s{k}.stl"
        cortes = _remallar(subdividida if subdividir else sin_subdividir, factor * objetivo, iteraciones, ruta,
                           atar[0] * objetivo if atar else None)
        if cortes:
            con_cortes.append((cortes, k, ruta))
            continue
        if probar(ruta, False, f"strategy {k + 1}"):
            hecho = True
            break
    # Ninguna superficie limpia dio una malla fiel: probar las que tienen menos cortes, primero tal
    # cual (tetgen a veces las acepta) y después reparadas.
    if not hecho:
        for cortes, k, ruta in sorted(con_cortes)[:2]:
            if probar(ruta, False, f"strategy {k + 1}, {cortes} intersecting faces") or \
               probar(ruta, True, f"strategy {k + 1} repaired"):
                break
    if mejor is None:
        for k in range(len(ESTRATEGIAS)):
            if os.path.exists(f"{salida}.s{k}.stl") and probar(f"{salida}.s{k}.stl", True, f"strategy {k + 1} repaired"):
                break
    if mejor is None:
        print("MESH_ERROR: tetgen could not fill the volume with any remeshing strategy, "
              "even after repairing the surface (MeshFix). Typical cause: a badly damaged STL, not "
              "watertight or self-intersecting. Repair the STL in your CAD or try another element size.", flush=True)
        sys.exit(1)

    _, vol_rel, puntos, tets, avisos, etiqueta, desv = mejor
    for a in avisos:
        print(a, flush=True)
    grid = pv.UnstructuredGrid({pv.CellType.TETRA: tets}, puntos)
    _reportar_calidad(grid)
    print(f"FIDELITY max_dev={desv:.4f} vol_rel={vol_rel:.5f} target={objetivo:.4f}", flush=True)
    np.savez(salida, points=puntos, cells=tets)
    for resto in [salida + e for e in (".pre.ply", ".base.ply", ".tet.npz")] + \
                 [f"{salida}.s{k}.stl" for k in range(len(ESTRATEGIAS))]:
        if os.path.exists(resto):
            os.remove(resto)
    print(f"MESH_OK  {etiqueta}  tetrahedra={len(tets)}  nodes={len(puntos)}", flush=True)


if __name__ == "__main__":
    main()
