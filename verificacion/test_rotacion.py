"""
Verificación de la ROTACIÓN de la matriz de rigidez (laminax_core.rotar_matriz_C).
================================================================================
Pregunta que responde: ¿son correctos (y consistentes) los términos de la matriz
rotada, incluidos los acoplamientos monoclínicos C16/C26/C36/C45?

Método: comparamos la ley constitutiva del MOTOR (calcular_esfuerzo con la C
rotada por rotar_matriz_C) contra una REFERENCIA INDEPENDIENTE construida rotando
el tensor de rigidez de 4º orden con la matriz de rotación R(θ) vía einsum.
Si el signo de C16/C26 estuviera mal, este test falla para deformaciones con
cortante a ángulos no triviales.

La ley del motor se evalúa "de verdad" (UFL sobre una celda hexaédrica real):
imponemos un campo de desplazamiento lineal u = eps · x  (=> sym(grad u) = eps
constante) y leemos el tensor de tensiones proyectado a DG0.
"""
import os
import sys
import numpy as np
from mpi4py import MPI

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ufl
from dolfinx import mesh, fem
from petsc4py.PETSc import ScalarType

from constitutivo import calcular_Cij, rotar_matriz_C, calcular_esfuerzo

# Índice de Voigt: (i,j) -> 0..5
VOIGT = {(0, 0): 0, (1, 1): 1, (2, 2): 2,
         (1, 2): 3, (2, 1): 3, (0, 2): 4, (2, 0): 4, (0, 1): 5, (1, 0): 5}


def dict_a_6x6(C):
    """Construye la matriz de Voigt 6x6 a partir del dict ortótropo (sin acoplar)."""
    M = np.zeros((6, 6))
    M[0, 0], M[1, 1], M[2, 2] = C["C11"], C["C22"], C["C33"]
    M[0, 1] = M[1, 0] = C["C12"]
    M[0, 2] = M[2, 0] = C["C13"]
    M[1, 2] = M[2, 1] = C["C23"]
    M[3, 3], M[4, 4], M[5, 5] = C["C44"], C["C55"], C["C66"]
    return M


def voigt6x6_a_tensor4(M):
    """Pasa de 6x6 (Voigt) al tensor de 4º orden C_ijkl (3x3x3x3)."""
    C4 = np.zeros((3, 3, 3, 3))
    for i in range(3):
        for j in range(3):
            for k in range(3):
                for l in range(3):
                    C4[i, j, k, l] = M[VOIGT[(i, j)], VOIGT[(k, l)]]
    return C4


def rot_z(theta):
    c, s = np.cos(theta), np.sin(theta)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]])


def sigma_referencia(C4, theta, eps):
    """REFERENCIA INDEPENDIENTE: rota el tensor 4º orden y aplica sigma=C':eps."""
    R = rot_z(theta)
    C4r = np.einsum('ip,jq,kr,ls,pqrs->ijkl', R, R, R, R, C4)
    return np.einsum('ijkl,kl->ij', C4r, eps)


def sigma_motor(C_dict, theta, eps):
    """LEY DEL MOTOR evaluada en UFL sobre una celda real."""
    domain = mesh.create_box(MPI.COMM_WORLD,
                             [np.array([0., 0., 0.]), np.array([1., 1., 1.])],
                             [1, 1, 1], cell_type=mesh.CellType.hexahedron)
    V = fem.functionspace(domain, ("Lagrange", 1, (3,)))
    # u = eps · x  => deformación constante = eps
    eps_c = eps  # capturado por la lambda

    def campo(x):
        return np.vstack([eps_c[0, 0] * x[0] + eps_c[0, 1] * x[1] + eps_c[0, 2] * x[2],
                          eps_c[1, 0] * x[0] + eps_c[1, 1] * x[1] + eps_c[1, 2] * x[2],
                          eps_c[2, 0] * x[0] + eps_c[2, 1] * x[1] + eps_c[2, 2] * x[2]])
    uh = fem.Function(V)
    uh.interpolate(campo)

    th = fem.Constant(domain, ScalarType(theta))
    C_rot = rotar_matriz_C(C_dict, th)
    s = calcular_esfuerzo(ufl.sym(ufl.grad(uh)), C_rot)

    Wt = fem.functionspace(domain, ("DG", 0, (3, 3)))
    sf = fem.Function(Wt)
    sf.interpolate(fem.Expression(s, Wt.element.interpolation_points))
    return sf.x.array[:9].reshape(3, 3)


def test():
    print("\n" + "=" * 70)
    print("TEST ROTACIÓN  —  motor vs rotación tensorial independiente (einsum)")
    print("=" * 70)

    # Material ORTÓTROPO marcado (E1 != E2) para que la rotación sea no trivial
    C = calcular_Cij(E1=4000., E2=2000., E3=2500.,
                     nu12=0.30, nu13=0.25, nu23=0.35,
                     G12=900., G13=800., G23=700.)
    C4 = voigt6x6_a_tensor4(dict_a_6x6(C))

    # Deformación de prueba CON cortante (activa C16/C26)
    eps = np.array([[1.0e-3, 0.6e-3, 0.2e-3],
                    [0.6e-3, -0.4e-3, 0.3e-3],
                    [0.2e-3, 0.3e-3, 0.5e-3]])

    todos_ok = True
    for grados in [0.0, 30.0, 45.0, 60.0, 90.0]:
        th = np.deg2rad(grados)
        s_ref = sigma_referencia(C4, th, eps)
        s_mot = sigma_motor(C, th, eps)
        err = np.max(np.abs(s_mot - s_ref)) / np.max(np.abs(s_ref))
        ok = err < 1e-10
        todos_ok &= ok
        print(f"  θ={grados:5.1f}°   error_max(σ) = {err:.2e}   {'PASA ✅' if ok else 'FALLA ❌'}")

    print("-" * 70)
    if todos_ok:
        print("  RESULTADO: rotar_matriz_C es CONSISTENTE con la rotación tensorial.")
        print("  -> El signo de C16/C26/C36/C45 es correcto (autoconsistente). #6 cerrado.")
    else:
        print("  RESULTADO: ¡INCONSISTENCIA detectada en la rotación!  Revisar C16/C26.")
    return todos_ok


if __name__ == "__main__":
    test()
