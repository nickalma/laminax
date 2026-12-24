"""
Verificación de la TERMOELASTICIDAD (recuperación de tensión).
==============================================================
Principio físico: un cuerpo LIBRE (sin coacciones que impidan dilatar) sometido
a un campo de temperatura cuya deformación térmica es COMPATIBLE no desarrolla
tensión. La tensión real es σ = C:(ε_total − ε_térmica); si se omite la resta de
la eigenstrain térmica (bug histórico), aparece una tensión FALSA enorme.

Reproducimos el gradiente térmico en Z del solver (warping) sobre un bloque con
restricción mínima 3-2-1 (estáticamente determinada => no induce tensión) y
comparamos las dos fórmulas de recuperación.
"""
import os
import sys
import numpy as np
from mpi4py import MPI

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ufl
from dolfinx import mesh, fem
from dolfinx.fem.petsc import LinearProblem
from petsc4py.PETSc import ScalarType

from constitutive import calcular_Cij, rotar_matriz_C, calcular_esfuerzo


def bc_punto_comp(V, comp, punto):
    """Fija la componente comp (0/1/2) a cero en el nodo más cercano a 'punto'."""
    px, py, pz = punto
    Vc, _ = V.sub(comp).collapse()
    dofs = fem.locate_dofs_geometrical(
        (V.sub(comp), Vc),
        lambda x: np.isclose(x[0], px) & np.isclose(x[1], py) & np.isclose(x[2], pz))
    cero = fem.Function(Vc)
    cero.x.array[:] = 0.0
    return fem.dirichletbc(cero, dofs, V.sub(comp))


def test():
    print("\n" + "=" * 70)
    print("T4  THERMOELASTICITY  —  free block under a gradient, σ must be ≈ 0")
    print("=" * 70)

    Lx, Ly, Lz = 40.0, 20.0, 10.0
    dT = -40.0
    # Material ortótropo con dilatación anisótropa (como el PLA del proyecto)
    C = calcular_Cij(3000., 3000., 2600., 0.36, 0.38, 0.40, 1000., 800., 700.)
    alpha = [6e-5, 8e-5, 1e-4]

    domain = mesh.create_box(MPI.COMM_WORLD,
                             [np.array([0., 0., 0.]), np.array([Lx, Ly, Lz])],
                             [12, 6, 4], cell_type=mesh.CellType.hexahedron)
    V = fem.functionspace(domain, ("Lagrange", 1, (3,)))
    theta0 = fem.Constant(domain, ScalarType(0.0))
    C_rot = rotar_matriz_C(C, theta0)

    # Gradiente térmico en Z (igual que el solver): dT a z=Lz, 0 a z=0
    x = ufl.SpatialCoordinate(domain)
    dT_grad = dT * (x[2] - 0.0) / Lz
    eps_term = ufl.as_tensor([[alpha[0] * dT_grad, 0, 0],
                              [0, alpha[1] * dT_grad, 0],
                              [0, 0, alpha[2] * dT_grad]])

    u = ufl.TrialFunction(V)
    v = ufl.TestFunction(V)
    a = ufl.inner(calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_rot), ufl.sym(ufl.grad(v))) * ufl.dx
    L = ufl.inner(calcular_esfuerzo(eps_term, C_rot), ufl.sym(ufl.grad(v))) * ufl.dx

    # Restricción mínima 3-2-1 (no impide dilatar => no induce tensión)
    bcs = [bc_punto_comp(V, 0, (0, 0, 0)), bc_punto_comp(V, 1, (0, 0, 0)), bc_punto_comp(V, 2, (0, 0, 0)),
           bc_punto_comp(V, 1, (Lx, 0, 0)), bc_punto_comp(V, 2, (Lx, 0, 0)),
           bc_punto_comp(V, 2, (0, Ly, 0))]

    prob = LinearProblem(a, L, bcs=bcs, petsc_options={"ksp_type": "preonly", "pc_type": "lu"},
                         petsc_options_prefix="term_ver_")
    uh = prob.solve()

    # Escala de referencia: tensión característica si NO se dilatara (orden de magnitud)
    sigma_escala = abs(C["C11"] * alpha[0] * dT)

    Wt = fem.functionspace(domain, ("DG", 0, (3, 3)))

    def max_sigma(expr):
        f = fem.Function(Wt)
        f.interpolate(fem.Expression(expr, Wt.element.interpolation_points))
        n = domain.topology.index_map(3).size_local
        return float(np.max(np.abs(f.x.array.reshape(n, 3, 3))))

    eps_tot = ufl.sym(ufl.grad(uh))
    s_buggy = max_sigma(calcular_esfuerzo(eps_tot, C_rot))                 # σ = C:ε   (MAL)
    s_ok = max_sigma(calcular_esfuerzo(eps_tot - eps_term, C_rot))         # σ = C:(ε-ε_th) (BIEN)

    print(f"  Characteristic stress (scale)           : {sigma_escala:.2f} MPa")
    print(f"  σ_max OLD formula  C:ε                  : {s_buggy:.3f} MPa   (FALSE stress, ~{s_buggy/sigma_escala*100:.0f}% of scale)")
    print(f"  σ_max NEW formula  C:(ε−ε_thermal)      : {s_ok:.4f} MPa   ({s_ok/sigma_escala*100:.1f}% of scale; →0 on refinement, O(h))")
    # La fórmula correcta deja solo error de discretización (pequeño y convergente a 0);
    # la vieja deja una tensión falsa del orden de la escala característica.
    ok = (s_ok < 0.05 * sigma_escala) and (s_ok < 0.1 * s_buggy)
    print("-" * 70)
    print(f"  {'PASS ✅  (the correction removes the false stress)' if ok else 'FAIL ❌'}")
    return ok


if __name__ == "__main__":
    test()
