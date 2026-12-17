# LAMINAX — Teoría desde primeros principios

Este documento **deriva** toda la física-matemática del motor desde cero: no enuncia las
ecuaciones, las construye. Está pensado para que un ingeniero pueda reconstruir y explicar
cada paso sin mirar el código. La máxima profundidad está en la cadena **continuo → ley de
material → forma débil → FEM → solver** (bloques 1–11), que es la columna vertebral.

**Notación.** Usamos índices `i,j,k,l ∈ {1,2,3}` (= x,y,z) y el **convenio de suma de
Einstein**: un índice repetido en un término se suma. Ej.: `aᵢbᵢ = a₁b₁+a₂b₂+a₃b₃`.
`∂ᵢ ≡ ∂/∂xᵢ`. Unidades: **mm, N, MPa** (coherentes: N/mm² = MPa).

---

# PARTE I — MECÁNICA DEL CONTINUO (de qué ecuación partimos)

Todo el motor existe para resolver **una** incógnita: el campo de desplazamientos
$\mathbf{u}(\mathbf{x})=(u_1,u_2,u_3)$, que dice cuánto se mueve cada punto material. De
`u` se derivan deformación, tensión y rotura. Vamos a construir la ecuación que cumple `u`.

## 1. Cinemática: el tensor de deformación

### 1.1 El gradiente de desplazamiento mezcla deformación y rotación
Dos puntos vecinos separados por $d\mathbf{x}$. Tras deformar, el desplazamiento relativo
entre ellos es, a primer orden (Taylor):

$$d\mathbf{u} = \nabla\mathbf{u}\,d\mathbf{x}, \qquad (\nabla\mathbf{u})_{ij}=\partial_j u_i$$

`∇u` (matriz 3×3) contiene **dos fenómenos físicos distintos** mezclados: el estiramiento
real y un giro rígido local. Hay que separarlos porque **girar no cuesta energía ni genera
tensión**. Cualquier matriz se descompone única en simétrica + antisimétrica:

$$\nabla\mathbf{u}=\underbrace{\tfrac12(\nabla\mathbf{u}+\nabla\mathbf{u}^\top)}_{\boldsymbol\varepsilon}+\underbrace{\tfrac12(\nabla\mathbf{u}-\nabla\mathbf{u}^\top)}_{\boldsymbol\omega}$$

### 1.2 Por qué la deformación es la parte simétrica
La parte antisimétrica $\boldsymbol\omega$ es una **rotación infinitesimal**: aplicada a
$d\mathbf{x}$ equivale a $\boldsymbol\theta\times d\mathbf{x}$ (giro rígido), que no cambia
longitudes ni ángulos. Lo que deforma es lo que queda:

$$\boxed{\;\varepsilon_{ij}=\tfrac12\left(\partial_j u_i+\partial_i u_j\right)\;}$$

Esto es **hipótesis de pequeñas deformaciones** (linealizamos: ignoramos términos
$\nabla u\cdot\nabla u$). Válido para piezas rígidas con cargas de servicio; es la base de
toda la elasticidad lineal.

### 1.3 Significado de cada componente
- **Diagonales** $\varepsilon_{11}$: estiramiento unitario en x ($\Delta L/L$). Adimensional.
- **Fuera de diagonal** $\varepsilon_{12}=\tfrac12(\partial_2u_1+\partial_1u_2)$: la **mitad**
  del cierre del ángulo recto entre los ejes 1 y 2.

Ese "½" es el origen del **factor 2 ingenieril**: el ingeniero usa la **distorsión angular**
$\gamma_{12}=2\varepsilon_{12}$ = cierre angular total (lo que se mide). Aparecerá en Voigt (§4).

> **En código:** `ufl.sym(ufl.grad(u))` es exactamente $\tfrac12(\nabla u+\nabla u^\top)$.

## 2. Estática: el tensor de tensión y la ecuación de equilibrio

### 2.1 Tensión de Cauchy
Corta el sólido por un plano de normal $\mathbf{n}$. El material de un lado ejerce sobre el
otro una **fuerza por unidad de área**, el vector tracción $\mathbf{t}$. Cauchy probó (con un
balance de fuerzas en un tetraedro infinitesimal) que $\mathbf{t}$ depende **linealmente** de
$\mathbf{n}$:

$$t_i=\sigma_{ij}n_j$$

Eso *define* el tensor de tensión $\sigma$ (9 componentes; $\sigma_{ij}$ = componente $i$ de
la tracción sobre la cara de normal $j$).

### 2.2 σ es simétrico (conservación del momento angular)
Balance de momentos en un cubito de lado $dx$: los cortantes $\sigma_{12}$ y $\sigma_{21}$
crean pares opuestos. Para que el cubito no gire con aceleración angular $\to\infty$ al
hacer $dx\to0$, deben equilibrarse:

$$\boxed{\;\sigma_{ij}=\sigma_{ji}\;}$$

Consecuencia: solo **6 componentes independientes**. (Lo mismo que ε.) Esto habilita Voigt.

### 2.3 La ecuación de gobierno: equilibrio
Segunda ley de Newton sobre un trozo arbitrario $\Omega$ del sólido (estático):

$$\underbrace{\int_{\partial\Omega}\mathbf{t}\,dS}_{\text{fuerzas de superficie}}+\underbrace{\int_\Omega\mathbf{f}\,dV}_{\text{fuerzas de volumen}}=0$$

Con $t_i=\sigma_{ij}n_j$ y el **teorema de la divergencia** $\int_{\partial\Omega}\sigma_{ij}n_j\,dS=\int_\Omega\partial_j\sigma_{ij}\,dV$:

$$\int_\Omega(\partial_j\sigma_{ij}+f_i)\,dV=0\quad\forall\,\Omega\;\Rightarrow\;\boxed{\;\partial_j\sigma_{ij}+f_i=0\;}\;\;\text{(o }\nabla\!\cdot\sigma+\mathbf{f}=0\text{)}$$

Como vale para *cualquier* subregión, el integrando es nulo punto a punto. Esta es la **PDE
del problema** (forma fuerte). Faltan las condiciones de contorno:
- **Dirichlet** (esencial): $\mathbf{u}=\bar{\mathbf u}$ en $\Gamma_D$ (donde sujetas/anclas).
- **Neumann** (natural): $\sigma\mathbf{n}=\bar{\mathbf t}$ en $\Gamma_N$ (donde cargas).

Tenemos 3 ecuaciones (i=1,2,3) y 6 incógnitas de σ. Falta cerrar el sistema relacionando σ
con la deformación: la **ley de material**.

---

# PARTE II — LEY DE MATERIAL (cómo responde el plástico)

## 3. Ley de Hooke generalizada y ortotropía

### 3.1 De 81 a 21 a 9 constantes
La relación lineal más general entre dos tensores de 2º orden es un tensor de **4º orden**:

$$\sigma_{ij}=C_{ijkl}\,\varepsilon_{kl}\qquad (3^4=81\text{ números})$$

Las simetrías reducen drásticamente:
- $\sigma$ simétrico ⟹ $C_{ijkl}=C_{jikl}$.
- $\varepsilon$ simétrico ⟹ $C_{ijkl}=C_{ijlk}$.
- Existencia de energía de deformación $W=\tfrac12\varepsilon_{ij}C_{ijkl}\varepsilon_{kl}$
  con $\sigma=\partial W/\partial\varepsilon$ ⟹ **simetría mayor** $C_{ijkl}=C_{klij}$.

Esto deja **21 constantes** (anisótropo general). Si además el material tiene **3 planos de
simetría ortogonales** (es **ortótropo**), se anulan todos los acoplamientos
normal-cortante y cortante-cortante en los ejes propios, y quedan **9 constantes
independientes**. Una pieza FDM es ortótropa: distinta rigidez en X (a lo largo del cordón),
Y (lateral en plano) y Z (entre capas, la dirección débil). Por eso elegimos este modelo.

### 3.2 Las 9 constantes de ingeniería y la matriz de flexibilidad
Es más intuitivo escribir la relación inversa $\varepsilon=S\sigma$ (S = **flexibilidad**),
porque cada término se mide directamente en un ensayo. En notación de Voigt (§4), el bloque
normal es:

$$
\begin{bmatrix}\varepsilon_1\\\varepsilon_2\\\varepsilon_3\end{bmatrix}=
\begin{bmatrix}
1/E_1 & -\nu_{21}/E_2 & -\nu_{31}/E_3\\
-\nu_{12}/E_1 & 1/E_2 & -\nu_{32}/E_3\\
-\nu_{13}/E_1 & -\nu_{23}/E_2 & 1/E_3
\end{bmatrix}
\begin{bmatrix}\sigma_1\\\sigma_2\\\sigma_3\end{bmatrix}
$$

y los cortantes desacoplados: $\gamma_{23}=\sigma_{23}/G_{23}$, etc.

**Significado:** tira en dirección 1 con $\sigma_1$ ⟹ se estira $\varepsilon_1=\sigma_1/E_1$
(define $E_1$) y se encoge en 2 con $\varepsilon_2=-\nu_{12}\varepsilon_1$ (define $\nu_{12}$).

### 3.3 Reciprocidad: por qué solo 3 Poisson independientes
S debe ser **simétrica** (porque C lo es, simetría mayor). Igualar términos fuera de
diagonal da las **relaciones recíprocas**:

$$\boxed{\;\frac{\nu_{ij}}{E_i}=\frac{\nu_{ji}}{E_j}\;}\quad\Rightarrow\quad \nu_{21}=\nu_{12}\frac{E_2}{E_1},\;\dots$$

Por eso solo $\nu_{12},\nu_{13},\nu_{23}$ son libres. En el código, esto es exactamente
`nu21 = nu12*E2/E1`.

### 3.4 Invertir S → C (de dónde salen las fórmulas Cᵢⱼ)
El motor necesita la **rigidez** $C=S^{-1}$. Invertir el bloque normal 3×3 da, con el
**determinante reducido**

$$D=1-\nu_{12}\nu_{21}-\nu_{23}\nu_{32}-\nu_{13}\nu_{31}-2\,\nu_{12}\nu_{23}\nu_{31}$$

los términos (resultado del cofactor/determinante de la 3×3):

$$C_{11}=\frac{E_1(1-\nu_{23}\nu_{32})}{D},\quad C_{12}=\frac{E_1(\nu_{21}+\nu_{31}\nu_{23})}{D},\quad\dots\quad C_{44}=G_{23},\;C_{55}=G_{13},\;C_{66}=G_{12}$$

(los cortantes se invierten triviales porque están desacoplados). Estas son **exactamente**
las fórmulas de `constitutivo.py → calcular_Cij`.

### 3.5 Estabilidad termodinámica = C definida positiva
La energía de deformación $W=\tfrac12\varepsilon^\top C\varepsilon$ debe ser **> 0** para
cualquier deformación no nula (si no, el material liberaría energía al deformarse: imposible).
Eso exige que **C sea definida positiva**, cuya condición necesaria aquí es $D>0$ (más
positividad de las diagonales). El código lanza `ValueError` si $D\le0$: es un **filtro
físico** que será crucial cuando metas constantes calibradas a mano.

## 4. Notación de Voigt (por qué y con qué cuidado)

Como σ y ε tienen solo 6 componentes independientes, se apilan en **vectores de 6** y C pasa
de tensor 81 a **matriz 6×6**. Convenio:

$$[\sigma]=(\sigma_{11},\sigma_{22},\sigma_{33},\sigma_{23},\sigma_{13},\sigma_{12})$$
$$[\varepsilon]=(\varepsilon_{11},\varepsilon_{22},\varepsilon_{33},\underbrace{2\varepsilon_{23}}_{\gamma_{23}},\underbrace{2\varepsilon_{13}}_{\gamma_{13}},\underbrace{2\varepsilon_{12}}_{\gamma_{12}})$$

**El factor 2 en las deformaciones (no en las tensiones)** es el detalle que más errores
causa: se mete para que el producto energético siga siendo $W=\tfrac12[\sigma]^\top[\varepsilon]$
sin factores sueltos. Por eso en `constitutivo.py → calcular_esfuerzo` ves `g12 = 2.0*e12`.

---

# PARTE III — DEL MATERIAL REAL AL MATERIAL EFECTIVO

Aquí entra "la pieza tal como se imprimió". El G-code nos da, en cada punto, **cuánto** material
hay (fracción de volumen) y **cómo está orientado** (θ). Convertimos eso en una C efectiva.

## 5. Fracción de volumen desde el G-code (conservación de masa)
**Archivos:** `gcode.py`, `material.py`.

El único dato físicamente exacto del slicer es el eje **E**: mm de filamento empujados. Un
filamento de diámetro $d$ tiene sección $A_{fil}=\tfrac\pi4 d^2$; un avance $\Delta E$ deposita

$$V_{seg}=A_{fil}\,\Delta E\quad[\text{mm}^3]$$

(conservación de volumen: lo que entra por el extrusor queda en la pieza). Repartiendo ese
volumen en celdas de un grid de fondo:

$$vf(\text{celda})=\frac{\sum V_{dep}\text{ en la celda}}{V_{celda}}\in[0,1]$$

$vf$ es la **densidad relativa** $\bar\rho=\rho_{aparente}/\rho_{macizo}$, separada por tipo
(wall, skin, infill). Es la magnitud que alimenta la homogeneización.

En el motor (`mapa_material`) el volumen de cada punto se reparte **a lo ancho del cordón**, y la
media se toma respecto al volumen de **pieza** dentro de la ventana, no al de la ventana: así se
conserva la masa y el borde de la pieza no se diluye. La densidad de la fase de relleno es
$\rho=V_{relleno}/V_{fase}$ en una ventana mayor que su celda repetitiva.

## 6. Homogeneización: leyes de relleno calculadas por celda
**Archivos:** `homogeneizar.py`, `relleno.py`, `resuelve.py` (sección 3).

El infill es una estructura **celular**. Gibson-Ashby explica la forma de la ley tratando las
paredes de celda como vigas: si se doblan, $E^*/E_s\sim\bar\rho^{2}$; si se estiran,
$E^*/E_s\sim\bar\rho$. Pero los coeficientes dependen de la topología, de la dirección y del
ángulo, y no se pueden copiar de ensayos con pared sin contar el shell dos veces.

Por eso cada patrón (grid, triangles, honeycomb, rectilinear, gyroid, cubic) se **calcula**:
se resuelve su celda periódica con un método FFT (Galerkin, operador de Green del esquema rotado
de Willot, gradiente conjugado), con hueco a $10^{-4}$ del sólido y vóxeles de ocupación parcial
para que una pared más fina que un vóxel siga conectada. Se obtienen, en los ejes de la celda,
$E_{xy}$, $E_z$, $G_z$, $G_{xy}$ y la resistencia macroscópica de cada modo (tensión que lleva el
p99 de Von Mises local a la unidad). Contrastado con el laminado exacto, la teoría de vigas y la
ley de cubic medida por filaSim (T11).

**Mezcla de fases** en cada elemento: fase maciza $\phi_s$ (pared + piel, en la dirección del
cordón) y fase de relleno $1-\phi_s$ a su propia densidad $\rho$, en los ejes de su celda:

$$C_{eff}=\phi_s\,C_{fil}(\theta)+(1-\phi_s)\,D\,C_{fil}\,D\,(\theta_{relleno})$$

con $D=\mathrm{diag}(\sqrt{f_{xy}},\sqrt{f_{xy}},\sqrt{f_z})$ y los cortantes escalados aparte. La
congruencia $D\,C\,D$ conserva la positividad para cualquier ley; escalar $C_{13}$ con $f_z$ no
lo hacía (Grid por debajo de ~25 % daba energía negativa).

## 7. Orientación del cordón θ y rotación de C
**Archivos:** `material.py` (θ), `constitutivo.py → rotar_matriz_C`.

### 7.1 Promediar ángulos: el truco del ángulo doble
La dirección del cordón es $\theta=\operatorname{atan2}(\Delta y,\Delta x)$ del movimiento.
Pero una línea recorrida a $\theta$ o a $\theta+\pi$ es **la misma orientación** (período
$\pi$, no $2\pi$). Promediar θ directamente es erróneo (179° y −179° darían ≈0°). Se promedia
el ángulo doble (que sí tiene período $2\pi$ para una línea):

$$\theta_{celda}=\tfrac12\operatorname{atan2}\big(\langle\sin2\theta\rangle,\langle\cos2\theta\rangle\big)$$

### 7.2 Rotar la rigidez (tensor de 4º orden)
$C_{eff}$ está en ejes del cordón (eje 1 = extrusión). El cordón está girado θ respecto a
los ejes globales ⟹ hay que rotar C. Como C es 4º orden:

$$C'_{ijkl}=R_{ip}R_{jq}R_{kr}R_{ls}\,C_{pqrs}$$

con R la matriz de rotación de θ en torno a Z. Expandido en Voigt ($m=\cos\theta$,
$n=\sin\theta$) da las **fórmulas cerradas de Jones**, p.ej.
$C'_{11}=m^4C_{11}+2m^2n^2(C_{12}+2C_{66})+n^4C_{22}$. Lo importante físicamente: al rotar
**fuera de los ejes de ortotropía** aparecen acoplamientos **monoclínicos** $C_{16},C_{26},
C_{36},C_{45}$ que **acoplan tracción con cortante**. Un cordón a 45° tracciona y cizalla a
la vez (como tirar de una tela en diagonal). Ignorarlos = error en toda orientación ≠ 0°/90°.

> **Bug histórico corregido:** los signos de $C_{16},C_{26},C_{36}$ estaban invertidos vs
> Jones. Verificado contra la rotación tensorial directa con `einsum` a ~1e-15
> (`verificacion/test_rotacion.py`).

---

# PARTE IV — DEL CONTINUO AL ORDENADOR (FEM)

Ya tenemos la PDE (`∂ⱼσᵢⱼ+fᵢ=0`) cerrada con `σ=C(x):ε(u)`. C varía punto a punto (material
del G-code). No hay solución analítica para geometría arbitraria ⟹ FEM.

## 8. De la forma fuerte a la forma débil (el corazón del método)

### 8.1 Por qué no se usa la forma fuerte
La forma fuerte exige que `u` sea **dos veces derivable en todo punto** y que la ecuación se
cumpla **puntualmente**. Con C discontinuo (cambia de tet a tet) eso es imposible. Cambio de
estrategia: no exigir cumplimiento puntual, sino **promediado contra toda función de prueba**.

### 8.2 Residuo ponderado
Multiplicamos la PDE por una **función de prueba** $\mathbf{v}$ (un *desplazamiento virtual*
admisible, con $\mathbf{v}=0$ en $\Gamma_D$ porque ahí `u` ya está fijado) e integramos:

$$\int_\Omega(\partial_j\sigma_{ij}+f_i)\,v_i\,dV=0\qquad\forall\,\mathbf v$$

### 8.3 Integración por partes (baja el orden y saca la carga)
Regla del producto: $\partial_j(\sigma_{ij}v_i)=(\partial_j\sigma_{ij})v_i+\sigma_{ij}\partial_j v_i$.
Despejando el primer término e integrando con el teorema de la divergencia:

$$\int_\Omega(\partial_j\sigma_{ij})v_i\,dV=\underbrace{\int_{\partial\Omega}\sigma_{ij}n_j\,v_i\,dS}_{\text{frontera}}-\int_\Omega\sigma_{ij}\partial_j v_i\,dV$$

Dos consecuencias **clave**:
1. **Baja el orden de derivación**: ya no aparecen derivadas segundas de `u`, solo primeras.
   Eso permite usar funciones **lineales a trozos** (que no son C²). Es lo que hace viable el FEM.
2. **La carga aparece sola**: en $\Gamma_N$, $\sigma_{ij}n_j=\bar t_i$ (la tracción aplicada).
   Por eso Neumann se llama **condición natural** — no se impone, emerge de la integral. En
   $\Gamma_D$ la integral de frontera muere porque $v=0$ ahí.

Como σ es simétrico, $\sigma_{ij}\partial_j v_i=\sigma_{ij}\varepsilon_{ij}(v)$. Sustituyendo
$\sigma=C:\varepsilon(u)$:

$$\boxed{\;\int_\Omega\varepsilon(\mathbf v):C:\varepsilon(\mathbf u)\,dV=\int_\Omega\mathbf f\cdot\mathbf v\,dV+\int_{\Gamma_N}\bar{\mathbf t}\cdot\mathbf v\,dS\quad\forall\,\mathbf v\;}$$

### 8.4 Es el Principio de los Trabajos Virtuales (significado físico)
- Izquierda = **trabajo interno** de las tensiones reales ante la deformación virtual $\varepsilon(v)$.
- Derecha = **trabajo externo** de las cargas ante el desplazamiento virtual $v$.

Que sean iguales **para todo** virtual `v` ⟺ el cuerpo está en equilibrio. La forma débil
**no es un truco**: es la afirmación energética del equilibrio. (Equivale a minimizar la
energía potencial total $\Pi=\tfrac12\int\varepsilon:C:\varepsilon-\int f\cdot u$.)

## 9. Discretización de Galerkin → sistema lineal

### 9.1 Subespacio finito
`u` tiene infinitos grados de libertad. La aproximamos como combinación de un número
**finito** de funciones base conocidas $\boldsymbol\phi_j$:

$$\mathbf u(\mathbf x)\approx\mathbf u_h=\sum_{j=1}^N U_j\,\boldsymbol\phi_j(\mathbf x)$$

Los coeficientes $U_j$ son los **valores nodales** del desplazamiento (las incógnitas, ahora
finitas). **Galerkin**: usar las *mismas* funciones como pruebas, $\mathbf v=\boldsymbol\phi_i$.

### 9.2 El sistema KU=F
Metiendo $u_h$ y $v=\phi_i$ en la forma débil, y como es lineal en `u`:

$$\sum_j\Big(\underbrace{\int_\Omega\varepsilon(\phi_i):C:\varepsilon(\phi_j)\,dV}_{K_{ij}}\Big)U_j=\underbrace{\int_\Omega\mathbf f\cdot\phi_i+\int_{\Gamma_N}\bar{\mathbf t}\cdot\phi_i}_{F_i}$$

$$\boxed{\;K\,U=F\;}$$

`K` es la **matriz de rigidez** global (la versión matricial de $F=kx$: $K_{ij}$ = fuerza en
el dof $i$ por desplazamiento unidad del dof $j$). Propiedades que importan al solver:
- **Simétrica** ($K_{ij}=K_{ji}$, porque C tiene simetría mayor).
- **Definida positiva** tras imponer Dirichlet (porque la energía $U^\top K U=2W>0$).
- **Dispersa** (cada nodo solo interactúa con sus vecinos de elemento).

## 10. Elementos, funciones de forma y *shear locking*
**Archivo:** `resuelve.py`, sección 4 (`fem.functionspace(..., orden_elemento)`).

### 10.1 Qué es una función de forma
Las $\phi_j$ se construyen **trozo a trozo** sobre cada tetraedro: $\phi_j$ vale 1 en su nodo
$j$, 0 en los demás, e interpola entre medias. El grado del polinomio dentro del elemento fija
qué puede representar:
- **Orden 1 (lineal):** `u` lineal en el tet ⟹ $\varepsilon=\nabla u$ **constante** por elemento.
- **Orden 2 (cuadrático):** `u` cuadrático ⟹ $\varepsilon$ varía **linealmente**.

### 10.2 Locking, derivado
En **flexión pura**, la fibra superior se estira y la inferior se comprime: $\varepsilon_{xx}$
debe variar **linealmente con la altura** y el cortante $\varepsilon_{xy}$ debe ser **cero**.

Un elemento **lineal** tiene $\varepsilon$ constante ⟹ **no puede** representar esa variación
lineal de $\varepsilon_{xx}$. Para "encajar" la geometría flexionada, se ve forzado a generar
un $\varepsilon_{xy}$ **espurio** (cortante parásito) que en la realidad no existe. Ese
cortante falso almacena energía → el elemento **aparenta mucha más rigidez** de la real
(flecha 15–60% menor según malla). Es el *shear locking*.

Los elementos de **orden 2** sí permiten $\varepsilon$ lineal ⟹ representan la flexión sin
cortante falso ⟹ ~1% de error con muchas menos incógnitas que refinar. **Por eso el motor usa
orden 2**, y por eso la viga gruesa coincide con teoría de vigas. (Los campos de material —vf,
θ, tensión— son **DG-0**, constantes por elemento, porque son datos del G-code, no incógnitas.)

## 11. Condiciones de contorno, carga térmica y resolución

### 11.1 Dirichlet y Neumann en la práctica
- **Anclajes (Dirichlet):** se fija $u=0$ en los dofs de las caras localizadas (empotramiento).
  Se imponen modificando K y F (filas/columnas de esos dofs).
- **Fuerzas (Neumann) — conversión N→MPa:** el usuario da una **fuerza total** $\mathbf F$ [N].
  El FEM necesita una **tracción** (presión) [MPa]. Se mide el área real de la cara integrando
  1 sobre ella, $A=\int_{\Gamma_N}1\,dS$, y se reparte uniformemente:
  $$\bar{\mathbf t}=\mathbf F/A\quad[\text{MPa}]$$
  Esa $\bar t$ entra en el término $\int_{\Gamma_N}\bar t\cdot v\,dS$ de F.

### 11.2 Carga térmica como *eigenstrain* (derivación)
Un $\Delta T$ genera dilatación libre. La deformación **total** se parte en elástica + térmica:

$$\varepsilon=\varepsilon_{el}+\varepsilon_{term},\qquad \varepsilon_{term}=\alpha\,\Delta T\;(\text{anisótropa: }\alpha_x,\alpha_y,\alpha_z)$$

**La tensión solo viene de la parte elástica** (dilatar libremente no tensiona):

$$\sigma=C:\varepsilon_{el}=C:(\varepsilon-\varepsilon_{term})$$

Metiendo esto en la forma débil, el término térmico pasa al lado derecho como **carga
equivalente**:

$$\int_\Omega\varepsilon(v):C:\varepsilon(u)\,dV=\int\dots+\underbrace{\int_\Omega\varepsilon(v):C:\varepsilon_{term}\,dV}_{\text{carga térmica equivalente}}$$

El motor modela **warping**: $\Delta T$ con gradiente lineal en Z (0 en la cama, máximo
arriba). Como todo es lineal, **superposición**: $u_{total}=u_{mec}+u_{term}$.

### 11.3 Resolución del sistema (CG + GAMG + modos rígidos)
**Archivo:** `resuelve.py`, sección 5.

`KU=F` con K simétrica definida positiva (SPD) y dispersa. Se resuelve con **Gradiente
Conjugado (CG)**: método iterativo que **minimiza la energía** $\tfrac12U^\top KU-U^\top F$
sobre subespacios de Krylov crecientes. Para SPD es óptimo; converge en pasos $\sim\sqrt{\kappa}$
($\kappa$ = número de condición de K).

**Precondicionador GAMG (multigrid algebraico):** $\kappa$ es enorme (malla fina + contraste
material/aire $10^6$ por SIMP). El multigrid resuelve los modos suaves del error en mallas
"gruesas" virtuales y los rápidos en la fina ⟹ acelera CG drásticamente.

**Near-nullspace (modos de cuerpo rígido):** el multigrid necesita conocer los movimientos de
**energía nula** para coarsen bien en elasticidad: los **6 modos rígidos** (3 traslaciones + 3
rotaciones). Las rotaciones, linealizadas, son campos $\mathbf r\times\hat{\mathbf e}_k$:

$$\text{rot Z}=(-y,x,0),\quad\text{rot Y}=(z,0,-x),\quad\text{rot X}=(0,-z,y)$$

Se construyen, **ortonormalizan** y se pasan a PETSc. Sin esto, GAMG converge fatal con el
contraste SIMP.

**Fallback LU:** si CG no converge (razón < 0; típico con mallas mal condicionadas por el
contraste — el "razón −8" que vimos), se reintenta con solver **directo LU** (factorización
exacta $K=LU$). Más lento pero infalible. Si ni LU ⟹ probablemente faltan anclajes (la pieza
"vuela": movimiento de sólido rígido, K singular) y se avisa.

---

# PARTE V — POSTPROCESO: TENSIONES Y ROTURA

## 12. Recuperación de tensiones y rotación inversa
**Archivo:** `resuelve.py`, sección 6.

Con `u` resuelto, la tensión real (descontando la térmica, §11.2):

$$\sigma_{real}=C_{eff,rot}:(\varepsilon(u_{total})-\varepsilon_{term})$$

> **Bug corregido:** antes se hacía $\sigma=C:\varepsilon_{total}$ (sin restar la eigenstrain)
> ⟹ tensión falsa con carga térmica. Verificado: un bloque libre bajo gradiente debe dar σ≈0
> (se dilata sin tensionarse). Ahora lo cumple (`test_termico.py`).

Los criterios de rotura viven en los **ejes del cordón** (X = filamento, Z = entre capas), pero
$\sigma_{real}$ está en ejes globales. Se rota la tensión de vuelta con −θ (transformación de
tensor de **2º orden** en el plano):

$$\sigma_1=m^2\sigma_x+n^2\sigma_y+2mn\,\sigma_{xy},\quad \sigma_{12}=-mn\,\sigma_x+mn\,\sigma_y+(m^2-n^2)\sigma_{xy},\;\dots$$

## 13. Criterios de rotura

### 13.1 Tsai-Wu (cuadrático anisótropo)
Generaliza von Mises a material anisótropo con resistencias distintas a tracción y compresión.
Postula una **superficie de fallo cuadrática** en el espacio de tensiones:

$$\text{TW}=F_i\sigma_i+F_{ij}\sigma_i\sigma_j=1\;(\text{en rotura})$$

Los coeficientes codifican las resistencias medidas ($X_T,X_C$ = tracción/compresión en eje
del cordón; $Z_T$ = adhesión entre capas, la débil; $S$ = cortantes):

$$F_1=\tfrac1{X_T}-\tfrac1{X_C}\;(\text{capta la asimetría T/C}),\quad F_{11}=\tfrac1{X_TX_C},\quad F_{44}=\tfrac1{S_{YZ}^2},\quad F_{12}=-\tfrac12\sqrt{F_{11}F_{22}}$$

`TW<1` seguro, `=1` rotura. El término lineal capta que el material aguanta distinto a
tracción que a compresión; el cuadrático, la interacción entre componentes.

### 13.2 Factor de seguridad (solución cuadrática exacta)
¿Por cuánto $\lambda$ multiplico la carga hasta romper? Como σ es lineal con la carga,
$\sigma\to\lambda\sigma$ en Tsai-Wu da una ecuación de 2º grado en λ:

$$A\lambda^2+B\lambda-1=0,\quad A=F_{ij}\sigma_i\sigma_j\;(\text{cuadrático}),\;B=F_i\sigma_i\;(\text{lineal})$$
$$\boxed{\;\text{FoS}=\frac{-B+\sqrt{B^2+4A}}{2A}\;}$$

Como $A>0$ (forma definida positiva), el discriminante $B^2+4A>0$ siempre ⟹ **sin NaNs**.
FoS=2.15 ⟹ "aguanta 2.15× la carga actual".

### 13.3 Hashin (modo de fallo físico) — adaptado a FDM en 3D
Tsai-Wu dice *si* rompe; Hashin dice *cómo*, separando dos mecanismos con ejes 1 = dirección
del cordón (fuerte), 2 = transversal en el plano de capa, **3 = Z = entre capas** (adhesión, el
eslabón débil del FDM). Con $\langle x\rangle_+=\max(x,0)$ (solo la tracción despega):

- **Rotura del cordón (fibra, dir. 1):** $(\sigma_1/X_T)^2$ a tracción, $(\sigma_1/X_C)^2$ a compresión.
- **Delaminación / matriz (3D):**
  $$\Big(\tfrac{\langle\sigma_2\rangle_+}{Y_T}\Big)^2+\Big(\tfrac{\langle\sigma_3\rangle_+}{Z_T}\Big)^2+\Big(\tfrac{\sigma_{12}}{S_{XY}}\Big)^2+\Big(\tfrac{\sigma_{13}}{S_{XZ}}\Big)^2+\Big(\tfrac{\sigma_{23}}{S_{YZ}}\Big)^2$$

El término $(\sigma_3/Z_T)^2$ es **clave en FDM**: si tiras en Z separando capas, la pieza
delamina aunque el cordón esté intacto. (Una versión anterior lo ignoraba y daba un modo de
fallo falso ante cargas en Z; corregido — el veredicto FoS siempre fue 3D vía Tsai-Wu.)
Comparando ambos índices en el punto crítico, el motor emite el **diagnóstico forense**:
ROTURA DE FILAMENTO vs DELAMINACIÓN. Verificado numéricamente: $\sigma_3=Z_T$ puro ⟹ índice
de delaminación = 1.0 (detectado), 0.0 en el criterio viejo.

### 13.4 Von Mises y Factor de Seguridad de la pieza
Cada elemento mezcla dos fases: maciza (pared y piel, ejes del cordón) y relleno (ejes de su celda,
leyes de `homogeneizar.py`). **Pared y piel:** Tsai-Wu y Hashin con la tensión en el material,
$\sigma_m=C_{fil}:\varepsilon$. **Relleno:** tensión macroscópica de la fase en los ejes de la celda,
frente a la resistencia macroscópica de la celda en cada modo (criterio cuadrático).

**FoS de la pieza** (`fallo.py`): el valor de un elemento es singular junto a un apoyo ideal, y un
percentil del volumen depende del tamaño de la pieza y esconde concentradores. Se promedia
$1/\mathrm{FoS}$ en una esfera de radio crítico ($2.5\,w$, distancia crítica) y se toma el peor
valor fuera de una zona junto a los apoyos ideales, que se informa aparte. El FoS de la pieza es el
menor de las dos fases: pared y piel (pierde su estructura) o relleno (primer daño interno).

## 14. Reacciones = verificación de equilibrio
**Archivo:** `resuelve.py`, sección 6 (auditoría de conectores).

El **residuo** del sistema resuelto:

$$\mathbf R=K\,U-F_{ext}$$

En los dofs **libres**, $R\approx0$ (es lo que impuso el equilibrio). En los dofs **anclados**
(Dirichlet), $R$ es exactamente la **fuerza de reacción** del apoyo. Sumando R sobre los nodos
de cada anclaje ⟹ reacción total $(F_x,F_y,F_z)$. Por la 3ª ley de Newton **reacción = carga
aplicada**: un chequeo de **equilibrio global independiente** del solver (así validamos que el
fallback LU dio una solución correcta). Con reacción + área se auditan uniones (adhesivo:
presión vs límite; tornillo: aplastamiento/cizalla).

---

# PARTE VI — EL PIPELINE EN LA PRÁCTICA (cómo lo ejecuta el software)

La teoría de arriba se ejecuta en **3 pasos** encadenados por `analizar.py`. La idea rectora
(ver "3 ideas"): **la geometría sale del STL; el material, del G-code**. Se juntan sobre la misma
malla.

## 15. PASO 1 — `prepara_pieza.py` (geometría + material → caché)

**a) Malla de la geometría (STL → tetraedros).** Los STL de CAD traen triángulos pésimos, así
que no se mallan tal cual: `mallador.py` (subproceso aislado, porque pymeshlab/tetgen chocan con
dolfinx) **remalla la superficie** uniforme con pymeshlab y la **rellena** con tetraedros de
calidad con tetgen. Si tetgen rechaza el STL (auto-intersecciones que el remallado no quita),
**MeshFix** lo repara y se reintenta. El tamaño de elemento lo fija `nivel_malla` (1–6) como
múltiplo de la **anchura de cordón** leída del G-code (no tiene sentido mallar más fino que el
cordón impreso); el interior lo engorda tetgen solo, así que el infill homogeneizado sale grueso
sin coste (§6). Si el STL viene a otra escala que lo impreso, se **escala** al tamaño real.

**b) Material del G-code.** `gcode.py` lee el eje E respetando el modo (M82 absoluto / M83
relativo) y **linealiza los arcos** G2/G3; deposita volumen solo en movimientos con avance XY
(§5). Un **control de conservación de masa** compara el volumen del parser con el que declara el
slicer (debe ser ~100%). `material.py` construye el mapa vf_wall/skin/infill y el ángulo θ del
cordón (truco del ángulo doble, §7.1) en un grid de fondo, y lo **homogeneiza** (§6).

**c) Alineación STL↔G-code.** El STL y el G-code están en marcos distintos (quien lamina coloca la
pieza en la cama como sea). Se recupera la rotación probando las **24 orientaciones ortogonales**
(un slicer solo coloca ortogonalmente) que cuadran la caja envolvente, se elige la de mayor
solape y se pule con **ICP**. El campo de material se muestrea sobre cada tetraedro en el marco
alineado. Todo se guarda en `CACHE/` (malla + campos vf/θ + metadatos).

## 16. PASO 2 — `resuelve.py` (FEM + fallo → reporte)

Carga el caché, construye la **C efectiva** por celda (§6) y la **rota** al ángulo del cordón
(§7.2). Localiza las condiciones de contorno por región —cara extrema (`end`), caja de dos
esquinas (`caja`) o cilindro (tornillo)— con **filtro por normal** para coger una superficie
limpia (p.ej. solo el suelo de una cuna, no las paredes; esto hace la carga mesh-independiente).
Las fuerzas en N se convierten a presión dividiendo por el área real de la cara. Monta la forma
débil (§8), ensambla $K$ una vez y resuelve con la **cadena de solvers**: CG+GAMG con los 6 modos
rígidos (§11.3) → si diverge, CG+hypre → si ambos fallan, **LU directo** (acotado por un límite de
DOF, para no agotar memoria a ciegas). Postprocesa tensiones en ejes del cordón (§12), evalúa
Tsai-Wu / FoS / Hashin / Von Mises p99 (§13) y **verifica el equilibrio por reacciones** (§14).
El reporte JSON incluye trazabilidad (**versión del motor + huella SHA1** de las entradas) y avisa
con honestidad (FoS saturado ⟹ "≥15"; FoS con la tensión en el material).

## 17. PASO 3 — `informe.py` (render + PDF)

Renderiza vistas 3D (pyvista, offscreen): desplazamiento deformado, Von Mises y Tsai-Wu (escala
recortada al p99, con detalle del punto crítico). Compone un **PDF profesional** (reportlab) con
identidad de marca: veredicto APTA/NO APTA, resumen, caso de carga, malla, resultados
interpretados, fabricación (peso/coste/tiempo de `fabricacion.py`), convergencia (si existe),
anexos numéricos con la trazabilidad, y un **aviso legal**.

## 18. Scripts auxiliares (no son el análisis, lo blindan o lo extienden)

- **`convergencia.py`** — re-malla a varios tamaños y tabula desplazamiento/FoS: demuestra que el
  resultado no depende de la malla (independencia = solución bien planteada).
- **`optimizar.py`** — barre la **densidad de relleno** (escalando vf_infill en memoria, sin
  re-laminar) y halla el relleno mínimo que cumple un FoS objetivo → curva material↔FoS y % de
  ahorro. Es la "ingeniería de optimización".
- **`checklist.py`** — control de calidad pre-entrega: lee lo ya generado y verifica alineación,
  equilibrio, calidad de malla, convergencia e identidad del caso (no re-resuelve nada).
- **`regresion.py`** — corre el pipeline en varias piezas reales y comprueba **invariantes** que
  nunca deben romperse (alineación<2mm, equilibrio<1%, resultados finitos). Correr tras tocar el motor.
- **`verificacion/`** — banco T1–T7 contra soluciones **analíticas** (independiente de calibración).

## 19. Perillas internas (variables de entorno, para depurar/optimizar)
`LAMINAX_PC` (precondicionador), `LAMINAX_MAXIT`, `LAMINAX_LU_DOF_LIMIT`, `LAMINAX_KSP_MONITOR`,
`LAMINAX_FORCE_SOLID` (aísla el efecto del campo vf), `LAMINAX_INFILL_SCALE` (lo usa `optimizar.py`).

---

# Verificación vs. Validación (el marco mental)
- **Verificación** ("¿resuelvo bien las ecuaciones?"): banco `verificacion/` contra soluciones
  **analíticas** — T1 tracción, T2 locking (Timoshenko), T3 rotación de C, T4 térmico, T5 solución
  manufacturada (MMS ortótropa, ~1e-15), T6 fuera de eje (vs rotación 4º-orden independiente), T7
  placa con agujero (Kirsch, Kt≈3). Exacto a precisión de máquina donde la solución es exacta. **Hecho.**
- **Validación** ("¿son las ecuaciones correctas para la realidad?"): comparar con **ensayos**.
  Es la **validación** pendiente: romper piezas reales (los ganchos de ensayo) y comparar carga de
  rotura, flecha y zona de fallo. Calibra también el radio crítico del FoS.

# Las 3 ideas que lo resumen
1. **Separar geometría (STL→malla conforme) de material (G-code→C efectiva).**
2. **Material efectivo continuo:** pared y piel ortótropas en la dirección del cordón + relleno
   con la ley calculada de su celda, a una escala de homogeneización desacoplada de la malla.
3. **FEM ortótropo verificado** (forma débil = trabajos virtuales, orden 2 anti-locking,
   CG+GAMG con modos rígidos, LU de respaldo) + **fallo anisótropo** (Tsai-Wu/Hashin) en ejes
   del cordón, con métricas mesh-estables y verificación por reacciones.
