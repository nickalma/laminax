"""
Banco de VERIFICACIÓN avanzada del motor LAMINAX (casos ortótropos).
====================================================================
Complementa T1-T4 con dos pruebas que ejercitan el OPERADOR ORTÓTROPO ROTADO
(el corazón del producto: material anisótropo con orientación de cordón θ):

  T5  Solución Manufacturada (MMS): se impone un campo de desplazamiento CUADRÁTICO
      conocido; con UFL se deriva la fuerza de volumen f = -div(σ(u)) que lo produce
      y se resuelve con f + Dirichlet = u en toda la frontera. Con elementos de orden 2
      el campo cuadrático está EN el espacio, así que el FE debe recuperarlo a
      precisión de máquina. Verifica ensamblaje + ley constitutiva rotada de una vez.

  T6  Fuera de eje (patch test): material ortótropo a θ=30°, deformación uniforme
      impuesta. La tensión FE se compara contra una rotación de rigidez de 4º orden
      calculada INDEPENDIENTEMENTE en numpy (einsum). Verifica que el operador
      ensamblado reproduce la ley rotada, incluido el acoplamiento cortante-extensión.

Uso:  python verification/test_advanced.py
"""
import os
import sys
import numpy as np
from mpi4py import MPI

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ufl
from dolfinx import mesh, fem
from dolfinx.fem import assemble_scalar, form
from dolfinx.fem.petsc import LinearProblem
from petsc4py.PETSc import ScalarType

from constitutive import calcular_Cij, rotar_matriz_C, calcular_esfuerzo
from test_engine import material_isotropo, veredicto, PETSC_OPTS

TOL_MMS = 1e-9        # el campo cuadrático está en el espacio Q2 -> exacto salvo redondeo
TOL_PATCH = 1e-9


def _material_ortotropo():
    """Material claramente anisótropo (para que la rotación importe)."""
    return calcular_Cij(E1=3000.0, E2=1500.0, E3=1200.0,
                        nu12=0.35, nu13=0.30, nu23=0.28,
                        G12=800.0, G13=700.0, G23=600.0)


# ----------------------------------------------------------------------------
# T5 — SOLUCIÓN MANUFACTURADA (MMS)
# ----------------------------------------------------------------------------
def test_mms():
    print("\n" + "=" * 70)
    print("T5  SOLUCIÓN MANUFACTURADA (MMS) — operador ortótropo rotado, orden 2")
    print("=" * 70)
    L = 10.0
    domain = mesh.create_box(MPI.COMM_WORLD, [np.zeros(3), np.array([L, L, L])],
                             [6, 6, 6], cell_type=mesh.CellType.hexahedron)
    V = fem.functionspace(domain, ("Lagrange", 2, (3,)))

    C = _material_ortotropo()
    theta = fem.Constant(domain, ScalarType(np.deg2rad(30.0)))   # cordón a 30°
    C_rot = rotar_matriz_C(C, theta)

    # Campo manufacturado CUADRÁTICO (deformaciones pequeñas)
    x = ufl.SpatialCoordinate(domain)
    a = 1e-4
    u_ex = ufl.as_vector([
        a * (x[0]**2 + 0.5 * x[1] * x[2]),
        a * (0.7 * x[1]**2 + 0.3 * x[0] * x[2]),
        a * (0.4 * x[2]**2 + 0.6 * x[0] * x[1]),
    ])
    sigma_ex = calcular_esfuerzo(ufl.sym(ufl.grad(u_ex)), C_rot)
    f = -ufl.div(sigma_ex)                                        # fuerza de volumen (UFL)

    u, v = ufl.TrialFunction(V), ufl.TestFunction(V)
    a_form = ufl.inner(calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_rot), ufl.sym(ufl.grad(v))) * ufl.dx
    L_form = ufl.inner(f, v) * ufl.dx

    # Dirichlet u = u_ex en TODA la frontera
    u_bc = fem.Function(V)
    u_bc.interpolate(fem.Expression(u_ex, V.element.interpolation_points))
    tdim = domain.topology.dim
    domain.topology.create_connectivity(tdim - 1, tdim)
    bfacets = mesh.exterior_facet_indices(domain.topology)
    bdofs = fem.locate_dofs_topological(V, tdim - 1, bfacets)
    bc = fem.dirichletbc(u_bc, bdofs)

    uh = LinearProblem(a_form, L_form, bcs=[bc], petsc_options=PETSC_OPTS,
                       petsc_options_prefix="mms_").solve()

    err = np.sqrt(domain.comm.allreduce(assemble_scalar(form(ufl.inner(uh - u_ex, uh - u_ex) * ufl.dx)), op=MPI.SUM))
    nrm = np.sqrt(domain.comm.allreduce(assemble_scalar(form(ufl.inner(u_ex, u_ex) * ufl.dx)), op=MPI.SUM))
    err_rel = err / nrm
    print(f"  error L2 relativo FE vs campo manufacturado = {err_rel:.2e}   {veredicto(err_rel, TOL_MMS)}")
    return err_rel <= TOL_MMS


# ----------------------------------------------------------------------------
# T6 — FUERA DE EJE (patch test con referencia numpy independiente)
# ----------------------------------------------------------------------------
def _C_dict_a_tensor(C):
    """dict ortótropo (θ=0) -> tensor de rigidez 3x3x3x3 (para rotar en numpy)."""
    C6 = np.zeros((6, 6))
    C6[0, 0], C6[1, 1], C6[2, 2] = C["C11"], C["C22"], C["C33"]
    C6[0, 1] = C6[1, 0] = C["C12"]
    C6[0, 2] = C6[2, 0] = C["C13"]
    C6[1, 2] = C6[2, 1] = C["C23"]
    C6[3, 3], C6[4, 4], C6[5, 5] = C["C44"], C["C55"], C["C66"]
    voigt = [(0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1)]
    T = np.zeros((3, 3, 3, 3))
    for a_, (i, j) in enumerate(voigt):
        for b_, (k, l) in enumerate(voigt):
            for (ii, jj) in {(i, j), (j, i)}:
                for (kk, ll) in {(k, l), (l, k)}:
                    T[ii, jj, kk, ll] = C6[a_, b_]
    return T


def test_offaxis():
    print("\n" + "=" * 70)
    print("T6  FUERA DE EJE (patch test) — acoplamiento cortante-extensión a θ=30°")
    print("=" * 70)
    L = 4.0
    domain = mesh.create_box(MPI.COMM_WORLD, [np.zeros(3), np.array([L, L, L])],
                             [3, 3, 3], cell_type=mesh.CellType.hexahedron)
    V = fem.functionspace(domain, ("Lagrange", 1, (3,)))

    C = _material_ortotropo()
    ang = np.deg2rad(30.0)
    theta = fem.Constant(domain, ScalarType(ang))
    C_rot = rotar_matriz_C(C, theta)

    # Deformación uniaxial uniforme impuesta: u = (eps*x, 0, 0)  -> patch test
    eps_xx = 1e-3
    x = ufl.SpatialCoordinate(domain)
    u_ex = ufl.as_vector([eps_xx * x[0], 0.0 * x[1], 0.0 * x[2]])

    u, v = ufl.TrialFunction(V), ufl.TestFunction(V)
    a_form = ufl.inner(calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_rot), ufl.sym(ufl.grad(v))) * ufl.dx
    L_form = ufl.inner(fem.Constant(domain, ScalarType((0.0, 0.0, 0.0))), v) * ufl.dx

    u_bc = fem.Function(V)
    u_bc.interpolate(fem.Expression(u_ex, V.element.interpolation_points))
    tdim = domain.topology.dim
    domain.topology.create_connectivity(tdim - 1, tdim)
    bfacets = mesh.exterior_facet_indices(domain.topology)
    bc = fem.dirichletbc(u_bc, fem.locate_dofs_topological(V, tdim - 1, bfacets))

    uh = LinearProblem(a_form, L_form, bcs=[bc], petsc_options=PETSC_OPTS,
                       petsc_options_prefix="off_").solve()

    # Tensión FE (uniforme) en la primera celda
    Wt = fem.functionspace(domain, ("DG", 0, (3, 3)))
    sf = fem.Function(Wt)
    sf.interpolate(fem.Expression(calcular_esfuerzo(ufl.sym(ufl.grad(uh)), C_rot),
                                  Wt.element.interpolation_points))
    n = domain.topology.index_map(tdim).size_local
    sig_fem = sf.x.array.reshape(n, 3, 3).mean(axis=0)

    # Referencia INDEPENDIENTE: rotar la rigidez 4º orden en numpy y aplicar eps
    R = np.array([[np.cos(ang), -np.sin(ang), 0], [np.sin(ang), np.cos(ang), 0], [0, 0, 1]])
    T = _C_dict_a_tensor(C)
    T_rot = np.einsum('ai,bj,ck,dl,ijkl->abcd', R, R, R, R, T)
    eps = np.zeros((3, 3)); eps[0, 0] = eps_xx
    sig_ref = np.einsum('ijkl,kl->ij', T_rot, eps)

    err = np.linalg.norm(sig_fem - sig_ref) / np.linalg.norm(sig_ref)
    acopl = sig_fem[0, 1] / sig_fem[0, 0]     # σ_xy/σ_xx: el acoplamiento fuera de eje
    print(f"  σ_xx={sig_fem[0,0]:.3f} MPa  σ_xy(acoplamiento)={sig_fem[0,1]:.3f} MPa  (σ_xy/σ_xx={acopl:.3f})")
    print(f"  error FE vs rotación 4º-orden independiente = {err:.2e}   {veredicto(err, TOL_PATCH)}")
    return err <= TOL_PATCH


if __name__ == "__main__":
    ok = test_mms() and test_offaxis()
    print(f"\nRESULTADO: {'PASA' if ok else 'FALLA'}")
    sys.exit(0 if ok else 1)
