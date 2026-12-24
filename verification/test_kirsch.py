"""
Verificación: PLACA CON AGUJERO a tracción — concentración de tensiones de Kirsch.
=================================================================================
Caso clásico de libro (Timoshenko): una placa grande a tracción uniaxial σ con un
agujero circular presenta, en el borde del agujero perpendicular a la carga, una
tensión tangencial ≈ 3·σ. El factor de concentración Kt = 3 es INDEPENDIENTE del
tamaño del agujero (para agujero pequeño frente a la placa).

Aquí se genera la geometría con gmsh (OpenCASCADE), se extraen nodos+tetraedros y se
construye la malla dolfinx directamente (el entorno no trae dolfinx.io.gmshio). Se
resuelve con el MISMO núcleo constitutivo del motor y se comprueba que el Kt calculado
se acerca a 3. Es una VALIDACIÓN aproximada (el pico es puntual y depende del refinado);
tolerancia ~10%.

Uso:  python verification/test_kirsch.py
"""
import os
import sys
import numpy as np
from mpi4py import MPI

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ufl
import basix.ufl
from dolfinx import mesh as dmesh, fem
from dolfinx.fem.petsc import LinearProblem
from petsc4py.PETSc import ScalarType

from constitutive import rotar_matriz_C, calcular_esfuerzo
from test_engine import material_isotropo, veredicto, PETSC_OPTS

KT_TEORICO = 3.0
TOL_REL = 0.12          # 12%: el pico es puntual y depende del refinado de malla


def _malla_placa_agujero(W, t, a):
    """Genera con gmsh una placa WxW espesor t con agujero central radio a, refinada
    cerca del agujero, y la devuelve como malla dolfinx (tetraedros)."""
    import gmsh
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.model.add("kirsch")
    occ = gmsh.model.occ
    box = occ.addBox(-W / 2, -W / 2, 0, W, W, t)
    cyl = occ.addCylinder(0, 0, -t, 0, 0, 3 * t, a)      # agujero pasante en z
    occ.cut([(3, box)], [(3, cyl)])
    occ.synchronize()

    # Refinado: fino junto al agujero (arista ~a/6), grueso lejos (~W/12)
    # Solo las curvas del agujero. Con todas las aristas (también las del borde de la placa) la malla
    # fina rodeaba toda la pieza: ~300 000 incógnitas y una factorización de más de 10 GB.
    curvas = []
    for _, c in gmsh.model.getEntities(1):
        x0, y0, _z0, x1, y1, _z1 = gmsh.model.getBoundingBox(1, c)
        if max(abs(x0), abs(x1), abs(y0), abs(y1)) < 1.5 * a:
            curvas.append(c)
    gmsh.model.mesh.field.add("Distance", 1)
    gmsh.model.mesh.field.setNumbers(1, "CurvesList", curvas)
    gmsh.model.mesh.field.setNumber(1, "Sampling", 200)
    gmsh.model.mesh.field.add("Threshold", 2)
    gmsh.model.mesh.field.setNumber(2, "InField", 1)
    gmsh.model.mesh.field.setNumber(2, "SizeMin", a / 6.0)
    gmsh.model.mesh.field.setNumber(2, "SizeMax", W / 12.0)
    gmsh.model.mesh.field.setNumber(2, "DistMin", a * 0.5)
    gmsh.model.mesh.field.setNumber(2, "DistMax", a * 3.0)
    gmsh.model.mesh.field.setAsBackgroundMesh(2)
    gmsh.option.setNumber("Mesh.Algorithm3D", 1)
    gmsh.model.mesh.generate(3)

    # Extraer nodos y tetraedros -> índices 0-based contiguos
    ntags, coords, _ = gmsh.model.mesh.getNodes()
    coords = coords.reshape(-1, 3)
    idx = {int(tg): i for i, tg in enumerate(ntags)}
    etypes, etags, enodes = gmsh.model.mesh.getElements(dim=3)
    tet_nodes = None
    for et, en in zip(etypes, enodes):
        if et == 4:                                       # 4 = tetraedro lineal
            tet_nodes = np.array([idx[int(t_)] for t_ in en], dtype=np.int64).reshape(-1, 4)
    gmsh.finalize()
    if tet_nodes is None or len(tet_nodes) == 0:
        raise RuntimeError("gmsh no generó tetraedros")

    c_el = basix.ufl.element("Lagrange", "tetrahedron", 1, shape=(3,))
    domain = dmesh.create_mesh(MPI.COMM_WORLD, tet_nodes, ufl.Mesh(c_el), coords)
    return domain


def test_kirsch():
    print("\n" + "=" * 70)
    print("T7  PLACA CON AGUJERO (concentración de Kirsch, Kt ≈ 3)")
    print("=" * 70)
    W, t, a = 80.0, 4.0, 6.0          # placa 80x80x4, agujero r=6 (W/a≈13 → far-field limpio)
    E, nu = 3000.0, 0.35
    U = 0.02                          # tracción por desplazamiento en x

    try:
        domain = _malla_placa_agujero(W, t, a)
    except Exception as e:
        print(f"  ⚠️  no se pudo generar la malla con gmsh: {e}")
        return False
    ncel = domain.topology.index_map(domain.topology.dim).size_local
    print(f"  malla: {ncel} tetraedros (refinada junto al agujero)")

    V = fem.functionspace(domain, ("Lagrange", 2, (3,)))
    C = material_isotropo(E, nu)
    theta = fem.Constant(domain, ScalarType(0.0))
    C_rot = rotar_matriz_C(C, theta)

    u, v = ufl.TrialFunction(V), ufl.TestFunction(V)
    a_form = ufl.inner(calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_rot), ufl.sym(ufl.grad(v))) * ufl.dx
    L_form = ufl.inner(fem.Constant(domain, ScalarType((0.0, 0.0, 0.0))), v) * ufl.dx

    # Control por desplazamiento: cara x=-W/2 fija en x, cara x=+W/2 estirada +U en x.
    # Bloqueo de sólido rígido: u_y=0 y u_z=0 en la cara x=-W/2.
    def cara(c, val):
        return lambda x: np.isclose(x[c], val)

    def bc_comp(comp, sel, val):
        Vc, _ = V.sub(comp).collapse()
        dofs = fem.locate_dofs_geometrical((V.sub(comp), Vc), sel)
        f = fem.Function(Vc); f.x.array[:] = val
        return fem.dirichletbc(f, dofs, V.sub(comp))

    bcs = [bc_comp(0, cara(0, -W / 2), 0.0), bc_comp(0, cara(0, W / 2), U),
           bc_comp(1, cara(0, -W / 2), 0.0), bc_comp(2, cara(0, -W / 2), 0.0)]

    # LU con MUMPS: el LU propio de PETSc, sin reordenar, llenaba 14 GB con esta malla cuadrática.
    opciones = dict(PETSC_OPTS, pc_factor_mat_solver_type="mumps")
    uh = LinearProblem(a_form, L_form, bcs=bcs, petsc_options=opciones,
                       petsc_options_prefix="kir_").solve()

    # σ_xx por celda; nominal = lejos del agujero, pico = junto al agujero
    Ws = fem.functionspace(domain, ("DG", 0))
    sxx = fem.Function(Ws)
    sxx.interpolate(fem.Expression(calcular_esfuerzo(ufl.sym(ufl.grad(uh)), C_rot)[0, 0],
                                   Ws.element.interpolation_points))
    centros = Ws.tabulate_dof_coordinates()
    r = np.hypot(centros[:, 0], centros[:, 1])
    vals = sxx.x.array
    nominal = float(np.median(vals[r > 0.7 * (W / 2)]))     # lejos del agujero
    pico = float(np.max(vals[r < 1.8 * a]))                 # junto al agujero
    kt = pico / nominal
    err = abs(kt - KT_TEORICO) / KT_TEORICO
    print(f"  σ nominal (lejos) = {nominal:.3f} MPa   σ pico (borde agujero) = {pico:.3f} MPa")
    print(f"  Kt calculado = {kt:.2f}   (teórico {KT_TEORICO})   error {100*err:.1f}%   {veredicto(err, TOL_REL)}")
    return err <= TOL_REL


if __name__ == "__main__":
    ok = test_kirsch()
    print(f"\nRESULTADO: {'PASA' if ok else 'FALLA'}")
    sys.exit(0 if ok else 1)
