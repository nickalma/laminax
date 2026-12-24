"""
Banco de VERIFICACIÓN del motor LAMINAX.
=========================================
"Verificación" = comprobar que resolvemos bien las ecuaciones, comparando
contra soluciones ANALÍTICAS exactas (no contra experimentos). Es independiente
de la calibración del material: usamos material isótropo simple con respuesta
conocida al 100%.

Cada test imprime el error relativo frente a la solución teórica y un veredicto.

Casos:
  T1  Barra a tracción uniaxial  -> debe ser exacto (patch test, error ~1e-12)
  T2  Viga cantilever a flexión  -> cuantifica el SHEAR LOCKING del hexaedro lineal

Uso:
  python verification/test_engine.py
"""
import os
import sys
import numpy as np
from mpi4py import MPI

# Permitir importar laminax_core desde la carpeta padre
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ufl
from dolfinx import mesh, fem
from dolfinx.fem.petsc import LinearProblem
from petsc4py.PETSc import ScalarType

from constitutive import calcular_Cij, rotar_matriz_C, calcular_esfuerzo

PETSC_OPTS = {"ksp_type": "preonly", "pc_type": "lu"}  # solver directo: cero error de iteración


def material_isotropo(E, nu):
    """Devuelve C (dict) para un material isótropo expresado vía la ruta ortótropa."""
    G = E / (2.0 * (1.0 + nu))
    return calcular_Cij(E, E, E, nu, nu, nu, G, G, G)


def resolver(V, C_dict, dirichlet_bcs, traccion_terms):
    """Resuelve elasticidad lineal con la ley constitutiva del núcleo.
    V: espacio de funciones (lo crea el caller para compartirlo con las BCs).
    traccion_terms: lista de (vector_traccion_MPa, ds_measure)."""
    domain = V.mesh
    theta0 = fem.Constant(domain, ScalarType(0.0))      # sin rotación
    C_rot = rotar_matriz_C(C_dict, theta0)

    u = ufl.TrialFunction(V)
    v = ufl.TestFunction(V)
    a = ufl.inner(calcular_esfuerzo(ufl.sym(ufl.grad(u)), C_rot), ufl.sym(ufl.grad(v))) * ufl.dx

    L = ufl.inner(fem.Constant(domain, ScalarType((0.0, 0.0, 0.0))), v) * ufl.dx
    for T_vec, ds_m in traccion_terms:
        Tc = fem.Constant(domain, ScalarType(tuple(T_vec)))
        L += ufl.inner(Tc, v) * ds_m

    problem = LinearProblem(a, L, bcs=dirichlet_bcs, petsc_options=PETSC_OPTS,
                            petsc_options_prefix="ver_")
    uh = problem.solve()
    return uh, C_rot


def stress_field(domain, uh, C_rot):
    """Proyecta el tensor de tensiones a DG0 y devuelve el array (n_cells, 3, 3)."""
    Wt = fem.functionspace(domain, ("DG", 0, (3, 3)))
    s = calcular_esfuerzo(ufl.sym(ufl.grad(uh)), C_rot)
    sf = fem.Function(Wt)
    sf.interpolate(fem.Expression(s, Wt.element.interpolation_points))
    n = domain.topology.index_map(domain.topology.dim).size_local
    return sf.x.array.reshape(n, 3, 3)


def bc_componente(domain, V, comp, plano_coord, valor_plano):
    """Fija la componente 'comp' (0=x,1=y,2=z) a cero en el plano coord==valor."""
    Vc, _ = V.sub(comp).collapse()
    dofs = fem.locate_dofs_geometrical(
        (V.sub(comp), Vc),
        lambda x: np.isclose(x[comp], valor_plano))
    cero = fem.Function(Vc)
    cero.x.array[:] = 0.0
    return fem.dirichletbc(cero, dofs, V.sub(comp))


def medida_cara(domain, eje, valor):
    """Crea una ds restringida a la cara {x[eje]==valor}."""
    fdim = domain.topology.dim - 1
    facets = mesh.locate_entities_boundary(domain, fdim,
                                           lambda x: np.isclose(x[eje], valor))
    marker = np.full(len(facets), 1, dtype=np.int32)
    tags = mesh.meshtags(domain, fdim, facets, marker)
    return ufl.Measure("ds", domain=domain, subdomain_data=tags)(1)


def veredicto(err, tol):
    return "PASS ✅" if err <= tol else "FAIL ❌"


# =============================================================================
# T1 — BARRA A TRACCIÓN UNIAXIAL (solución exacta)
# =============================================================================
def test_traccion():
    print("\n" + "=" * 70)
    print("T1  BAR IN UNIAXIAL TENSION  (expected: error ~1e-10, patch test)")
    print("=" * 70)
    E, nu = 3000.0, 0.35
    Lx, Ly, Lz = 40.0, 8.0, 8.0
    sigma_aplicada = 10.0  # MPa de tracción en x=Lx

    domain = mesh.create_box(MPI.COMM_WORLD,
                             [np.array([0.0, 0.0, 0.0]), np.array([Lx, Ly, Lz])],
                             [20, 4, 4], cell_type=mesh.CellType.hexahedron)
    C = material_isotropo(E, nu)
    V = fem.functionspace(domain, ("Lagrange", 1, (3,)))

    # Planos de simetría: u_x=0 en x=0, u_y=0 en y=0, u_z=0 en z=0
    bcs = [bc_componente(domain, V, 0, 0, 0.0),
           bc_componente(domain, V, 1, 1, 0.0),
           bc_componente(domain, V, 2, 2, 0.0)]
    ds_carga = medida_cara(domain, 0, Lx)

    uh, C_rot = resolver(V, C, bcs, [([sigma_aplicada, 0.0, 0.0], ds_carga)])

    # Solución analítica
    u_x_teorico = sigma_aplicada * Lx / E          # alargamiento axial exacto
    u_x_fem = float(np.max(uh.x.array.reshape(-1, 3)[:, 0]))
    err_u = abs(u_x_fem - u_x_teorico) / u_x_teorico

    sarr = stress_field(domain, uh, C_rot)
    sxx_fem = float(np.mean(sarr[:, 0, 0]))
    err_s = abs(sxx_fem - sigma_aplicada) / sigma_aplicada

    print(f"  Axial displacement  u_x : FEM={u_x_fem:.6e}  theory={u_x_teorico:.6e}  err={err_u:.2e}  {veredicto(err_u,1e-6)}")
    print(f"  Axial stress       σ_xx : FEM={sxx_fem:.6e}  theory={sigma_aplicada:.6e}  err={err_s:.2e}  {veredicto(err_s,1e-6)}")
    return err_u <= 1e-6 and err_s <= 1e-6


# =============================================================================
# T2 — VIGA CANTILEVER A FLEXIÓN (cuantifica el shear locking)
# =============================================================================
def test_cantilever():
    print("\n" + "=" * 70)
    print("T2  CANTILEVER BEAM IN BENDING  (measures SHEAR LOCKING of the linear hex)")
    print("=" * 70)
    E, nu = 3000.0, 0.35
    G = E / (2.0 * (1.0 + nu))
    Lx, b, h = 100.0, 10.0, 10.0     # esbelta: L/h = 10
    P = 50.0                          # carga transversal total (N) en z, en x=Lx

    I = b * h**3 / 12.0
    A = b * h
    w_EB = P * Lx**3 / (3.0 * E * I)                         # Euler-Bernoulli
    k = 5.0 / 6.0
    w_T = w_EB + P * Lx / (k * G * A)                        # Timoshenko (incluye cortante)

    print(f"  Euler-Bernoulli theory : w = {w_EB:.5f} mm")
    print(f"  Timoshenko theory      : w = {w_T:.5f} mm  (realistic 3D reference)")
    print(f"  {'mesh (nx,ny,nz)':<22}{'elem/thick.':<14}{'w_FEM (mm)':<14}{'w_FEM/w_T':<12}{'extra stiffness'}")

    C = material_isotropo(E, nu)
    resultados = []
    for nz in [1, 2, 4, 8]:
        nx = max(int(round(Lx / h * nz)), nz)   # mantiene elementos ~cúbicos
        ny = max(int(round(b / h * nz)), 1)
        domain = mesh.create_box(MPI.COMM_WORLD,
                                 [np.array([0.0, 0.0, 0.0]), np.array([Lx, b, h])],
                                 [nx, ny, nz], cell_type=mesh.CellType.hexahedron)
        V = fem.functionspace(domain, ("Lagrange", 1, (3,)))

        # Empotramiento total en x=0
        fdim = domain.topology.dim - 1
        facets_fix = mesh.locate_entities_boundary(domain, fdim, lambda x: np.isclose(x[0], 0.0))
        dofs_fix = fem.locate_dofs_topological(V, fdim, facets_fix)
        bc = fem.dirichletbc(np.zeros(3, dtype=ScalarType), dofs_fix, V)

        ds_tip = medida_cara(domain, 0, Lx)
        area_tip = b * h
        T = [0.0, 0.0, P / area_tip]      # traccion z = carga/área
        uh, _ = resolver(V, C, [bc], [(T, ds_tip)])

        w_fem = float(np.max(np.abs(uh.x.array.reshape(-1, 3)[:, 2])))
        ratio = w_fem / w_T
        extra = (1.0 / ratio - 1.0) * 100.0
        print(f"  ({nx},{ny},{nz})".ljust(22) + f"{nz}".ljust(14) +
              f"{w_fem:.5f}".ljust(14) + f"{ratio:.3f}".ljust(12) + f"+{extra:.0f}% stiffer")
        resultados.append((nz, w_fem, ratio))

    mejor = resultados[-1][2]
    print(f"\n  Diagnosis: with 1 element through the thickness the beam is ~{(1/resultados[0][2]-1)*100:.0f}% too stiff (locking).")
    print(f"  With 8 elements through the thickness it converges to {mejor*100:.0f}% of Timoshenko.")
    # El test "pasa" si CONVERGE al refinar (no si acierta a la primera)
    convergencia_ok = resultados[-1][2] > resultados[0][2] and abs(mejor - 1.0) < 0.15
    print(f"  Convergence on refinement: {veredicto(0 if convergencia_ok else 1, 0)}")
    return convergencia_ok


if __name__ == "__main__":
    print("\n############  LAMINAX VERIFICATION BENCH  ############")
    r1 = test_traccion()
    r2 = test_cantilever()
    print("\n" + "=" * 70)
    print(f"SUMMARY:  T1 tension = {'PASS' if r1 else 'FAIL'}   |   T2 cantilever/locking = {'PASS' if r2 else 'FAIL'}")
    print("=" * 70)
