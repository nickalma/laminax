"""
laminax_core.py
================
Núcleo físico-constitutivo del motor LAMINAX, extraído como módulo importable
y testeable de forma aislada.

Toda la matemática aquí es IDÉNTICA a la que vivía embebida en solve_mechanics.py.
El objetivo de separarla es poder verificarla contra soluciones analíticas
(ver carpeta verification/) sin arrastrar el pipeline de G-code y caché.

Convenciones:
- Sistema de unidades: N, mm, MPa  (longitud mm, fuerza N => tensión MPa).
- Notación de Voigt con multiplicador ingenieril 2 para cortantes.
- Las funciones que devuelven "C" devuelven un dict con claves
  C11..C66 (y, tras rotar, C16/C26/C36/C45 de acoplamiento monoclínico).
"""

import numpy as np
import ufl


# =============================================================================
# 1. MATRIZ DE RIGIDEZ ORTÓTROPA (constantes de ingeniería -> Cij)
# =============================================================================
def calcular_Cij(E1, E2, E3, nu12, nu13, nu23, G12, G13, G23):
    """Calcula las 9 constantes independientes de la matriz de rigidez C
    para un material ortótropo a partir de las constantes de ingeniería.

    Devuelve un dict con C11, C22, C33, C12, C13, C23, C44, C55, C66.
    Lanza ValueError si los parámetros violan la estabilidad termodinámica
    (matriz no definida positiva).
    """
    nu21 = nu12 * E2 / E1
    nu31 = nu13 * E3 / E1
    nu32 = nu23 * E3 / E2

    D = 1.0 - nu12 * nu21 - nu23 * nu32 - nu13 * nu31 - 2.0 * nu12 * nu23 * nu31
    if D <= 0:
        raise ValueError("Unstable elastic constants (they violate thermodynamics)")

    return {
        "C11": E1 * (1.0 - nu23 * nu32) / D,
        "C22": E2 * (1.0 - nu13 * nu31) / D,
        "C33": E3 * (1.0 - nu12 * nu21) / D,
        "C12": E1 * (nu21 + nu31 * nu23) / D,
        "C13": E1 * (nu31 + nu21 * nu32) / D,
        "C23": E2 * (nu32 + nu12 * nu31) / D,
        "C44": G23, "C55": G13, "C66": G12,
    }


# =============================================================================
# 2. ROTACIÓN DE LA MATRIZ DE RIGIDEZ EN EL PLANO XY (Transformación de Voigt)
# =============================================================================
def rotar_matriz_C(C_base, theta_rad):
    """Rota la matriz de rigidez ortótropa un ángulo theta alrededor del eje Z.

    C_base: dict con C11..C66 en ejes locales del material.
    theta_rad: ángulo (UFL expr o float) que forma el eje del cordón con X global.

    Devuelve un dict con C11..C66 más los acoplamientos monoclínicos
    C16, C26, C36, C45 que aparecen al rotar fuera de los ejes de ortotropía.
    """
    m = ufl.cos(theta_rad)
    n = ufl.sin(theta_rad)

    m2, n2 = m**2, n**2
    m3, n3 = m**3, n**3
    m4, n4 = m**4, n**4

    C11, C22, C33 = C_base["C11"], C_base["C22"], C_base["C33"]
    C12, C13, C23 = C_base["C12"], C_base["C13"], C_base["C23"]
    C44, C55, C66 = C_base["C44"], C_base["C55"], C_base["C66"]

    C_rot = {}
    # Términos normales
    C_rot["C11"] = m4 * C11 + 2 * m2 * n2 * (C12 + 2 * C66) + n4 * C22
    C_rot["C22"] = n4 * C11 + 2 * m2 * n2 * (C12 + 2 * C66) + m4 * C22
    C_rot["C33"] = C33

    # Términos cruzados normales
    C_rot["C12"] = m2 * n2 * (C11 + C22 - 4 * C66) + (m4 + n4) * C12
    C_rot["C13"] = m2 * C13 + n2 * C23
    C_rot["C23"] = n2 * C13 + m2 * C23

    # Términos cortantes puros
    C_rot["C44"] = m2 * C44 + n2 * C55
    C_rot["C55"] = n2 * C44 + m2 * C55
    C_rot["C66"] = m2 * n2 * (C11 + C22 - 2 * C12) + (m2 - n2) ** 2 * C66

    # Términos de acoplamiento (monoclínico) que aparecen al rotar.
    # CORRECCIÓN (2026-06-16): C16/C26/C36 tenían el signo invertido respecto a la
    # convención estándar (Jones). Verificado contra rotación tensorial 4º orden
    # (verification/test_rotation.py): con estos signos el motor coincide a ~1e-15
    # con la referencia independiente para cualquier ángulo. C45 ya era correcto.
    C_rot["C16"] = m3 * n * C11 - m * n3 * C22 - m * n * (m2 - n2) * (C12 + 2 * C66)
    C_rot["C26"] = m * n3 * C11 - m3 * n * C22 + m * n * (m2 - n2) * (C12 + 2 * C66)
    C_rot["C36"] = m * n * C13 - m * n * C23
    C_rot["C45"] = -m * n * C44 + m * n * C55

    return C_rot


# =============================================================================
# 3. LEY CONSTITUTIVA: esfuerzo = C : deformación  (con notación de Voigt)
# =============================================================================
def calcular_esfuerzo(eps, C):
    """Aplica la matriz de rigidez C (ya rotada al sistema global) a un tensor
    de deformación eps (3x3 simétrico) y devuelve el tensor de tensiones 3x3.

    C debe contener los términos de acoplamiento C16, C26, C36, C45
    (es decir, el dict que devuelve rotar_matriz_C).
    """
    e11, e22, e33 = eps[0, 0], eps[1, 1], eps[2, 2]
    e12, e13, e23 = eps[0, 1], eps[0, 2], eps[1, 2]

    # Deformaciones ingenieriles cortantes (multiplicador 2 de Voigt)
    g23, g13, g12 = 2.0 * e23, 2.0 * e13, 2.0 * e12

    s11 = C["C11"] * e11 + C["C12"] * e22 + C["C13"] * e33 + C["C16"] * g12
    s22 = C["C12"] * e11 + C["C22"] * e22 + C["C23"] * e33 + C["C26"] * g12
    s33 = C["C13"] * e11 + C["C23"] * e22 + C["C33"] * e33 + C["C36"] * g12

    s23 = C["C44"] * g23 + C["C45"] * g13
    s13 = C["C45"] * g23 + C["C55"] * g13
    s12 = C["C16"] * e11 + C["C26"] * e22 + C["C36"] * e33 + C["C66"] * g12

    return ufl.as_tensor([[s11, s12, s13], [s12, s22, s23], [s13, s23, s33]])


def escalar_rigidez(C, f_xy, f_z, f_sh, raiz, f_sxy=None):
    """Aplica los factores de rigidez como C' = D·C·D, con D = diag(√f_xy, √f_xy, √f_z).
    Una congruencia conserva la positividad: el resultado es físicamente admisible para cualquier
    combinación de factores. Escalar C13 y C23 directamente con f_z NO lo es: con Grid por debajo
    de ~25 % de densidad daba energía negativa y el solver divergía. `raiz` = sqrt de numpy o de UFL.
    f_sh: cortantes fuera del plano (C44, C55). f_sxy: cortante en el plano (C66); por defecto f_sh."""
    f_xz = raiz(f_xy * f_z)
    f_sxy = f_sh if f_sxy is None else f_sxy
    return {
        "C11": f_xy * C["C11"], "C22": f_xy * C["C22"], "C12": f_xy * C["C12"],
        "C33": f_z * C["C33"], "C13": f_xz * C["C13"], "C23": f_xz * C["C23"],
        "C44": f_sh * C["C44"], "C55": f_sh * C["C55"], "C66": f_sxy * C["C66"],
    }


def matriz_6x6(C):
    """Matriz de rigidez ortótropa 6x6 (numpy) desde el dict de componentes."""
    return np.array([
        [C["C11"], C["C12"], C["C13"], 0, 0, 0],
        [C["C12"], C["C22"], C["C23"], 0, 0, 0],
        [C["C13"], C["C23"], C["C33"], 0, 0, 0],
        [0, 0, 0, C["C44"], 0, 0],
        [0, 0, 0, 0, C["C55"], 0],
        [0, 0, 0, 0, 0, C["C66"]],
    ], dtype=float)
