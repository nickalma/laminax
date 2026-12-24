# LAMINAX — Theory from first principles

This document **derives** the physics and mathematics of the engine from scratch: it does not just
state the equations, it builds them. The aim is that an engineer can rebuild and explain every step
without reading the code. The most detail goes into the chain **continuum → material law → weak form
→ FEM → solver** (sections 1–11), which is the backbone.

**Notation.** Indices `i,j,k,l ∈ {1,2,3}` (= x,y,z) with the **Einstein summation convention**: an
index repeated in a term is summed, e.g. `aᵢbᵢ = a₁b₁+a₂b₂+a₃b₃`. `∂ᵢ ≡ ∂/∂xᵢ`. Units: **mm, N, MPa**
(consistent: N/mm² = MPa).

---

# PART I — CONTINUUM MECHANICS (the equation we start from)

The whole engine exists to find **one** unknown: the displacement field
$\mathbf{u}(\mathbf{x})=(u_1,u_2,u_3)$, how far each material point moves. Strain, stress and failure
all follow from `u`. We now build the equation `u` satisfies.

## 1. Kinematics: the strain tensor

### 1.1 The displacement gradient mixes strain and rotation
Take two neighbouring points separated by $d\mathbf{x}$. After deformation their relative
displacement is, to first order (Taylor):

$$d\mathbf{u} = \nabla\mathbf{u}\,d\mathbf{x}, \qquad (\nabla\mathbf{u})_{ij}=\partial_j u_i$$

The 3×3 matrix `∇u` mixes **two different physical effects**: real stretching and a local rigid
rotation. They must be separated, because **rotating costs no energy and creates no stress**. Any
matrix splits uniquely into a symmetric and an antisymmetric part:

$$\nabla\mathbf{u}=\underbrace{\tfrac12(\nabla\mathbf{u}+\nabla\mathbf{u}^\top)}_{\boldsymbol\varepsilon}+\underbrace{\tfrac12(\nabla\mathbf{u}-\nabla\mathbf{u}^\top)}_{\boldsymbol\omega}$$

### 1.2 Why strain is the symmetric part
The antisymmetric part $\boldsymbol\omega$ is an **infinitesimal rotation**: applied to $d\mathbf{x}$
it equals $\boldsymbol\theta\times d\mathbf{x}$ (a rigid turn), which changes no lengths or angles.
What deforms is the rest:

$$\boxed{\;\varepsilon_{ij}=\tfrac12\left(\partial_j u_i+\partial_i u_j\right)\;}$$

This is the **small-strain assumption** (we linearise, dropping $\nabla u\cdot\nabla u$ terms). It
holds for stiff parts under service loads and is the basis of all linear elasticity.

### 1.3 What each component means
- **Diagonal** $\varepsilon_{11}$: unit stretch along x ($\Delta L/L$), dimensionless.
- **Off-diagonal** $\varepsilon_{12}=\tfrac12(\partial_2u_1+\partial_1u_2)$: **half** the closing of
  the right angle between axes 1 and 2.

That "½" is where the **engineering factor of 2** comes from: engineers use the **shear strain**
$\gamma_{12}=2\varepsilon_{12}$, the full angle change (what is measured). It returns in Voigt
notation (§4).

> **In code:** `ufl.sym(ufl.grad(u))` is exactly $\tfrac12(\nabla u+\nabla u^\top)$.

## 2. Statics: the stress tensor and the equilibrium equation

### 2.1 Cauchy stress
Cut the solid with a plane of normal $\mathbf{n}$. The material on one side pushes on the other with a
**force per unit area**, the traction vector $\mathbf{t}$. Cauchy showed (balancing forces on an
infinitesimal tetrahedron) that $\mathbf{t}$ depends **linearly** on $\mathbf{n}$:

$$t_i=\sigma_{ij}n_j$$

This *defines* the stress tensor $\sigma$ (9 components; $\sigma_{ij}$ = component $i$ of the
traction on the face with normal $j$).

### 2.2 σ is symmetric (conservation of angular momentum)
Balance moments on a small cube of side $dx$: the shears $\sigma_{12}$ and $\sigma_{21}$ create
opposing couples. For the cube not to spin with angular acceleration $\to\infty$ as $dx\to0$, they
must cancel:

$$\boxed{\;\sigma_{ij}=\sigma_{ji}\;}$$

So only **6 components are independent** (as for ε). This is what makes Voigt notation possible.

### 2.3 The governing equation: equilibrium
Newton's second law on an arbitrary piece $\Omega$ of the solid (static):

$$\underbrace{\int_{\partial\Omega}\mathbf{t}\,dS}_{\text{surface forces}}+\underbrace{\int_\Omega\mathbf{f}\,dV}_{\text{body forces}}=0$$

With $t_i=\sigma_{ij}n_j$ and the **divergence theorem** $\int_{\partial\Omega}\sigma_{ij}n_j\,dS=\int_\Omega\partial_j\sigma_{ij}\,dV$:

$$\int_\Omega(\partial_j\sigma_{ij}+f_i)\,dV=0\quad\forall\,\Omega\;\Rightarrow\;\boxed{\;\partial_j\sigma_{ij}+f_i=0\;}\;\;\text{(or }\nabla\!\cdot\sigma+\mathbf{f}=0\text{)}$$

Since this holds for *any* subregion, the integrand vanishes point by point. This is the **PDE of the
problem** (strong form). It still needs boundary conditions:
- **Dirichlet** (essential): $\mathbf{u}=\bar{\mathbf u}$ on $\Gamma_D$ (where the part is held).
- **Neumann** (natural): $\sigma\mathbf{n}=\bar{\mathbf t}$ on $\Gamma_N$ (where it is loaded).

That gives 3 equations (i = 1, 2, 3) for 6 stress unknowns. To close the system we need to relate σ to
the strain: the **material law**.

---

# PART II — MATERIAL LAW (how the plastic responds)

## 3. Generalised Hooke's law and orthotropy

### 3.1 From 81 to 21 to 9 constants
The most general linear relation between two second-order tensors is a **fourth-order** tensor:

$$\sigma_{ij}=C_{ijkl}\,\varepsilon_{kl}\qquad (3^4=81\text{ numbers})$$

Symmetries cut this down sharply:
- $\sigma$ symmetric ⟹ $C_{ijkl}=C_{jikl}$.
- $\varepsilon$ symmetric ⟹ $C_{ijkl}=C_{ijlk}$.
- A strain energy $W=\tfrac12\varepsilon_{ij}C_{ijkl}\varepsilon_{kl}$ with
  $\sigma=\partial W/\partial\varepsilon$ exists ⟹ **major symmetry** $C_{ijkl}=C_{klij}$.

That leaves **21 constants** (general anisotropy). If the material also has **3 orthogonal planes of
symmetry** (it is **orthotropic**), every normal–shear and shear–shear coupling in its own axes
vanishes and **9 independent constants** remain. An FDM part is orthotropic: its stiffness differs
along X (the bead), Y (across the bead, in the layer) and Z (between layers, the weak direction).
That is why this model was chosen.

### 3.2 The 9 engineering constants and the compliance matrix
It is more intuitive to write the inverse relation $\varepsilon=S\sigma$ (S = **compliance**), because
each term is measured directly in a test. In Voigt notation (§4) the normal block is:

$$
\begin{bmatrix}\varepsilon_1\\\varepsilon_2\\\varepsilon_3\end{bmatrix}=
\begin{bmatrix}
1/E_1 & -\nu_{21}/E_2 & -\nu_{31}/E_3\\
-\nu_{12}/E_1 & 1/E_2 & -\nu_{32}/E_3\\
-\nu_{13}/E_1 & -\nu_{23}/E_2 & 1/E_3
\end{bmatrix}
\begin{bmatrix}\sigma_1\\\sigma_2\\\sigma_3\end{bmatrix}
$$

and the shears are uncoupled: $\gamma_{23}=\sigma_{23}/G_{23}$, and so on.

**Meaning:** pull along direction 1 with $\sigma_1$ ⟹ it stretches by $\varepsilon_1=\sigma_1/E_1$
(this defines $E_1$) and shrinks along 2 by $\varepsilon_2=-\nu_{12}\varepsilon_1$ (this defines
$\nu_{12}$).

### 3.3 Reciprocity: why only 3 Poisson ratios are independent
S must be **symmetric** (because C is, by major symmetry). Equating off-diagonal terms gives the
**reciprocal relations**:

$$\boxed{\;\frac{\nu_{ij}}{E_i}=\frac{\nu_{ji}}{E_j}\;}\quad\Rightarrow\quad \nu_{21}=\nu_{12}\frac{E_2}{E_1},\;\dots$$

So only $\nu_{12},\nu_{13},\nu_{23}$ are free. In the code this is exactly `nu21 = nu12*E2/E1`.

### 3.4 Inverting S → C (where the Cᵢⱼ formulas come from)
The engine needs the **stiffness** $C=S^{-1}$. Inverting the 3×3 normal block gives, with the
**reduced determinant**

$$D=1-\nu_{12}\nu_{21}-\nu_{23}\nu_{32}-\nu_{13}\nu_{31}-2\,\nu_{12}\nu_{23}\nu_{31}$$

the terms (from the cofactors of the 3×3):

$$C_{11}=\frac{E_1(1-\nu_{23}\nu_{32})}{D},\quad C_{12}=\frac{E_1(\nu_{21}+\nu_{31}\nu_{23})}{D},\quad\dots\quad C_{44}=G_{23},\;C_{55}=G_{13},\;C_{66}=G_{12}$$

(the shears invert trivially because they are uncoupled). These are **exactly** the formulas in
`constitutive.py → calcular_Cij`.

### 3.5 Thermodynamic stability = C positive definite
The strain energy $W=\tfrac12\varepsilon^\top C\varepsilon$ must be **> 0** for any non-zero strain
(otherwise the material would release energy by deforming, which is impossible). That requires **C to
be positive definite**, for which a necessary condition here is $D>0$ (plus positive diagonals). The
code raises `ValueError` if $D\le0$: a **physical filter** that matters when you enter hand-calibrated
constants.

## 4. Voigt notation (why, and with what care)

Since σ and ε have only 6 independent components, they are stacked in **6-vectors** and C becomes a
**6×6 matrix** instead of an 81-entry tensor. Convention:

$$[\sigma]=(\sigma_{11},\sigma_{22},\sigma_{33},\sigma_{23},\sigma_{13},\sigma_{12})$$
$$[\varepsilon]=(\varepsilon_{11},\varepsilon_{22},\varepsilon_{33},\underbrace{2\varepsilon_{23}}_{\gamma_{23}},\underbrace{2\varepsilon_{13}}_{\gamma_{13}},\underbrace{2\varepsilon_{12}}_{\gamma_{12}})$$

**The factor 2 goes on the strains (not the stresses).** It is the detail that causes most mistakes:
it is there so that the energy product stays $W=\tfrac12[\sigma]^\top[\varepsilon]$ with no stray
factors. That is why `constitutive.py → calcular_esfuerzo` has `g12 = 2.0*e12`.

---

# PART III — FROM THE REAL MATERIAL TO THE EFFECTIVE MATERIAL

This is where "the part as it was printed" comes in. At every point the G-code tells us **how much**
material there is (volume fraction) and **which way it runs** (θ). We turn that into an effective C.

## 5. Volume fraction from the G-code (conservation of mass)
**Files:** `gcode.py`, `material.py`.

The only physically exact figure the slicer gives is the **E** axis: mm of filament pushed. A
filament of diameter $d$ has cross-section $A_{fil}=\tfrac\pi4 d^2$, so a feed $\Delta E$ deposits

$$V_{seg}=A_{fil}\,\Delta E\quad[\text{mm}^3]$$

(conservation of volume: what goes into the extruder stays in the part). Spreading that volume over
the cells of a background grid:

$$vf(\text{cell})=\frac{\sum V_{dep}\text{ in the cell}}{V_{cell}}\in[0,1]$$

$vf$ is the **relative density** $\bar\rho=\rho_{apparent}/\rho_{solid}$, split by feature type
(wall, skin, infill). It is what feeds the homogenisation.

In the engine (`mapa_material`) each sample's volume is spread **across the bead width**, and each
layer over its real height. The average is taken over the **part** volume inside the window, not over
the window, so mass is conserved and the edge of the part is not diluted. The density of the infill
phase is $\rho=V_{infill}/V_{phase}$ over a window larger than its repeating cell.

Skin printed over a gap (**bridging**, the first skin layer over sparse infill or air) sags and
carries little load. Where the half-span under a skin bead exceeds $a_0$ the skin loses stiffness,
fully above $a_1$, and the layers above recover with $a_r$ (`print.bridge_skin_law`). This is a
cautious assumption, and the report says how much skin it affects.

## 6. Homogenisation: infill laws computed per cell
**Files:** `homogenize.py`, `infill.py`, `solve.py` (section 3).

Infill is a **cellular** structure. Gibson–Ashby explains the shape of the law by treating the cell
walls as beams: if they bend, $E^*/E_s\sim\bar\rho^{2}$; if they stretch, $E^*/E_s\sim\bar\rho$. But the
coefficients depend on topology, direction and angle, and they cannot be copied from tests on
specimens with walls without counting the shell twice.

So each pattern (grid, triangles, honeycomb, rectilinear, gyroid, cubic) is **computed**: its
periodic cell is solved with an FFT method (Galerkin, Green operator of Willot's rotated scheme,
conjugate gradient), with voids at $10^{-4}$ of the solid and partial-occupancy voxels so that a wall
thinner than a voxel stays connected. This gives, in the cell axes, $E_{xy}$, $E_z$, $G_z$, $G_{xy}$
and the macroscopic strength of each mode (the stress that brings the local Von Mises p99 to one).
Checked against the exact laminate, beam theory and the cubic law measured by filaSim (T11).

**Phase mixing** in each element: a solid phase $\phi_s$ (walls + skin, along the bead) and an infill
phase $1-\phi_s$ at its own density $\rho$, in the axes of its cell:

$$C_{eff}=\phi_s\,C_{fil}(\theta)+(1-\phi_s)\,D\,C_{fil}\,D\,(\theta_{infill})$$

with $D=\mathrm{diag}(\sqrt{f_{xy}},\sqrt{f_{xy}},\sqrt{f_z})$ and the shears scaled separately. The
congruence $D\,C\,D$ keeps positive definiteness for any law; scaling $C_{13}$ by $f_z$ did not (Grid
below ~25 % gave negative energy).

## 7. Bead direction θ and rotating C
**Files:** `material.py` (θ), `constitutive.py → rotar_matriz_C`.

### 7.1 Averaging angles: the double-angle trick
The bead direction is $\theta=\operatorname{atan2}(\Delta y,\Delta x)$ of the move. But a line run at
$\theta$ or at $\theta+\pi$ is **the same orientation** (period $\pi$, not $2\pi$). Averaging θ directly
is wrong (179° and −179° would give ≈0°). The double angle is averaged instead (it does have period
$2\pi$ for a line):

$$\theta_{cell}=\tfrac12\operatorname{atan2}\big(\langle\sin2\theta\rangle,\langle\cos2\theta\rangle\big)$$

### 7.2 Rotating the stiffness (a fourth-order tensor)
$C_{eff}$ is in bead axes (axis 1 = extrusion). The bead is turned θ from the global axes ⟹ C must
be rotated. Since C is fourth order:

$$C'_{ijkl}=R_{ip}R_{jq}R_{kr}R_{ls}\,C_{pqrs}$$

with R the rotation by θ about Z. Expanded in Voigt form ($m=\cos\theta$, $n=\sin\theta$) this gives
the **closed-form Jones formulas**, e.g. $C'_{11}=m^4C_{11}+2m^2n^2(C_{12}+2C_{66})+n^4C_{22}$. The
physical point: rotating **off the orthotropy axes** creates **monoclinic** couplings
$C_{16},C_{26},C_{36},C_{45}$ that **couple tension with shear**. A bead at 45° stretches and shears at
once (like pulling a cloth on the bias). Ignoring them is an error for every orientation other than
0°/90°. Checked against direct tensor rotation with `einsum` to ~1e-15 (`verification/test_rotation.py`).

---

# PART IV — FROM THE CONTINUUM TO THE COMPUTER (FEM)

We now have the PDE (`∂ⱼσᵢⱼ+fᵢ=0`) closed by `σ=C(x):ε(u)`. C varies from point to point (material
from the G-code). There is no analytical solution for arbitrary geometry ⟹ FEM.

## 8. From the strong form to the weak form (the heart of the method)

### 8.1 Why the strong form is not used
The strong form needs `u` to be **twice differentiable everywhere** and the equation to hold **at
every point**. With a discontinuous C (it changes from tet to tet) that is impossible. So we change
strategy: instead of pointwise, we ask for the equation to hold **on average against every test
function**.

### 8.2 Weighted residual
Multiply the PDE by a **test function** $\mathbf{v}$ (an admissible *virtual displacement*, with
$\mathbf{v}=0$ on $\Gamma_D$ because `u` is already fixed there) and integrate:

$$\int_\Omega(\partial_j\sigma_{ij}+f_i)\,v_i\,dV=0\qquad\forall\,\mathbf v$$

### 8.3 Integration by parts (lowers the order, brings out the load)
Product rule: $\partial_j(\sigma_{ij}v_i)=(\partial_j\sigma_{ij})v_i+\sigma_{ij}\partial_j v_i$.
Solving for the first term and using the divergence theorem:

$$\int_\Omega(\partial_j\sigma_{ij})v_i\,dV=\underbrace{\int_{\partial\Omega}\sigma_{ij}n_j\,v_i\,dS}_{\text{boundary}}-\int_\Omega\sigma_{ij}\partial_j v_i\,dV$$

Two **key** consequences:
1. **The derivative order drops**: no second derivatives of `u` remain, only first ones. That allows
   **piecewise linear** functions (which are not C²). This is what makes FEM possible.
2. **The load appears by itself**: on $\Gamma_N$, $\sigma_{ij}n_j=\bar t_i$ (the applied traction).
   That is why Neumann is called the **natural condition**: it is not imposed, it comes out of the
   integral. On $\Gamma_D$ the boundary integral vanishes because $v=0$ there.

Since σ is symmetric, $\sigma_{ij}\partial_j v_i=\sigma_{ij}\varepsilon_{ij}(v)$. Substituting
$\sigma=C:\varepsilon(u)$:

$$\boxed{\;\int_\Omega\varepsilon(\mathbf v):C:\varepsilon(\mathbf u)\,dV=\int_\Omega\mathbf f\cdot\mathbf v\,dV+\int_{\Gamma_N}\bar{\mathbf t}\cdot\mathbf v\,dS\quad\forall\,\mathbf v\;}$$

### 8.4 It is the principle of virtual work (physical meaning)
- Left side = **internal work** of the real stresses through the virtual strain $\varepsilon(v)$.
- Right side = **external work** of the loads through the virtual displacement $v$.

Equality **for every** virtual `v` ⟺ the body is in equilibrium. The weak form **is not a trick**: it
is the energy statement of equilibrium. (It is equivalent to minimising the total potential energy
$\Pi=\tfrac12\int\varepsilon:C:\varepsilon-\int f\cdot u$.)

## 9. Galerkin discretisation → linear system

### 9.1 Finite subspace
`u` has infinitely many degrees of freedom. We approximate it as a combination of a **finite** number
of known basis functions $\boldsymbol\phi_j$:

$$\mathbf u(\mathbf x)\approx\mathbf u_h=\sum_{j=1}^N U_j\,\boldsymbol\phi_j(\mathbf x)$$

The coefficients $U_j$ are the **nodal values** of the displacement (the unknowns, now finitely many).
**Galerkin**: use the *same* functions as tests, $\mathbf v=\boldsymbol\phi_i$.

### 9.2 The system KU = F
Putting $u_h$ and $v=\phi_i$ into the weak form, which is linear in `u`:

$$\sum_j\Big(\underbrace{\int_\Omega\varepsilon(\phi_i):C:\varepsilon(\phi_j)\,dV}_{K_{ij}}\Big)U_j=\underbrace{\int_\Omega\mathbf f\cdot\phi_i+\int_{\Gamma_N}\bar{\mathbf t}\cdot\phi_i}_{F_i}$$

$$\boxed{\;K\,U=F\;}$$

`K` is the global **stiffness matrix** (the matrix version of $F=kx$: $K_{ij}$ = force at DOF $i$
per unit displacement of DOF $j$). Properties that matter to the solver:
- **Symmetric** ($K_{ij}=K_{ji}$, because C has major symmetry).
- **Positive definite** once Dirichlet conditions are imposed (because the energy $U^\top K U=2W>0$).
- **Sparse** (each node only interacts with the nodes of its own elements).

## 10. Elements, shape functions and *shear locking*
**File:** `solve.py`, section 4 (`fem.functionspace(..., orden_elemento)`).

### 10.1 What a shape function is
The $\phi_j$ are built **piece by piece** on each tetrahedron: $\phi_j$ is 1 at its node $j$, 0 at the
others, and interpolates in between. The polynomial degree inside the element sets what it can
represent:
- **Order 1 (linear):** `u` linear in the tet ⟹ $\varepsilon=\nabla u$ **constant** per element.
- **Order 2 (quadratic):** `u` quadratic ⟹ $\varepsilon$ varies **linearly**.

### 10.2 Locking, derived
In **pure bending** the top fibre stretches and the bottom one shortens: $\varepsilon_{xx}$ must vary
**linearly with height** and the shear $\varepsilon_{xy}$ must be **zero**.

A **linear** element has constant $\varepsilon$ ⟹ it **cannot** represent that linear variation of
$\varepsilon_{xx}$. To fit the bent shape it is forced to create a **spurious** $\varepsilon_{xy}$
(parasitic shear) that does not exist in reality. That false shear stores energy → the element
**looks much stiffer** than it is (15–60 % less deflection depending on the mesh). This is *shear
locking*.

**Order 2** elements allow a linear $\varepsilon$ ⟹ they represent bending without false shear ⟹ ~1 %
error with far fewer unknowns than refining. **That is why the engine uses order 2**, and why a thick
beam matches beam theory (T2). (The material fields — vf, θ, stress — are **DG-0**, constant per
element, because they are data from the G-code, not unknowns.)

## 11. Boundary conditions, thermal load and solving

### 11.1 Dirichlet and Neumann in practice
- **Supports (Dirichlet):** $u=0$ is imposed on the DOFs of the selected faces (a clamp). This is
  done by modifying the rows and columns of K and F for those DOFs.
- **Forces (Neumann) — converting N to MPa:** the user gives a **total force** $\mathbf F$ [N]. FEM
  needs a **traction** (pressure) [MPa]. The real area of the region is measured by integrating 1
  over it, $A=\int_{\Gamma_N}1\,dS$, and the force is spread uniformly:
  $$\bar{\mathbf t}=\mathbf F/A\quad[\text{MPa}]$$
  That $\bar t$ enters the $\int_{\Gamma_N}\bar t\cdot v\,dS$ term of F.

Regions and force vectors are given in **STL coordinates**. The mesh may have been rotated, scaled
and moved to match the print (`geometry.orient_as_printed`); the engine maps every face back to the
STL frame before testing it against a region, and maps forces the other way.

### 11.2 Thermal load as an *eigenstrain* (derivation)
A $\Delta T$ causes free expansion. The **total** strain splits into elastic + thermal:

$$\varepsilon=\varepsilon_{el}+\varepsilon_{th},\qquad \varepsilon_{th}=\alpha\,\Delta T\;(\text{anisotropic: }\alpha_x,\alpha_y,\alpha_z)$$

**Stress only comes from the elastic part** (expanding freely does not stress the part):

$$\sigma=C:\varepsilon_{el}=C:(\varepsilon-\varepsilon_{th})$$

Putting this into the weak form moves the thermal term to the right-hand side as an **equivalent
load**:

$$\int_\Omega\varepsilon(v):C:\varepsilon(u)\,dV=\int\dots+\underbrace{\int_\Omega\varepsilon(v):C:\varepsilon_{th}\,dV}_{\text{equivalent thermal load}}$$

The engine models **warping**: `boundary_conditions.thermal.delta_T_C` is applied as a linear gradient
in Z, 0 at the bed and the full $\Delta T$ at the top of the part. Since everything is linear,
**superposition** holds: $u_{total}=u_{mech}+u_{th}$.

### 11.3 Solving the system (CG + GAMG + rigid-body modes)
**File:** `solve.py`, section 5.

`KU=F` with K symmetric positive definite (SPD) and sparse. It is solved with the **conjugate
gradient (CG)** method: an iterative method that **minimises the energy** $\tfrac12U^\top KU-U^\top F$
over growing Krylov subspaces. For SPD systems it is optimal and converges in $\sim\sqrt{\kappa}$ steps
($\kappa$ = condition number of K).

**GAMG preconditioner (algebraic multigrid):** $\kappa$ is large (fine mesh, and a strong stiffness
contrast between solid walls and sparse infill). Multigrid removes the smooth parts of the error on
virtual "coarse" meshes and the rough parts on the fine one ⟹ CG speeds up dramatically.

**Near-nullspace (rigid-body modes):** multigrid needs to know the **zero-energy** motions to coarsen
well in elasticity: the **6 rigid-body modes** (3 translations + 3 rotations). The rotations,
linearised, are the fields $\mathbf r\times\hat{\mathbf e}_k$:

$$\text{rot Z}=(-y,x,0),\quad\text{rot Y}=(z,0,-x),\quad\text{rot X}=(0,-z,y)$$

They are built, **orthonormalised** and handed to PETSc. Without them GAMG converges badly.

**Fallbacks:** if CG + GAMG does not converge, the engine retries GAMG with an SOR smoother, then CG + hypre
(up to a DOF limit), then a **direct LU** solve (exact factorisation $K=LU$), capped by a DOF limit so it never exhausts memory
blindly. If even LU fails, supports are probably missing (the part "floats": a rigid-body motion makes
K singular) and the report says so.

---

# PART V — POST-PROCESSING: STRESS AND FAILURE

## 12. Stress recovery and back-rotation
**File:** `solve.py`, section 6.

With `u` solved, the real stress (minus the thermal part, §11.2):

$$\sigma_{real}=C_{eff,rot}:(\varepsilon(u_{total})-\varepsilon_{th})$$

A free block under a temperature change must give σ ≈ 0 (it expands without stress); `test_thermal.py`
checks this.

The failure criteria live in **bead axes** (X = filament, Z = between layers), but $\sigma_{real}$ is
in global axes. The stress is rotated back by −θ (an in-plane **second-order** tensor transformation):

$$\sigma_1=m^2\sigma_x+n^2\sigma_y+2mn\,\sigma_{xy},\quad \sigma_{12}=-mn\,\sigma_x+mn\,\sigma_y+(m^2-n^2)\sigma_{xy},\;\dots$$

## 13. Failure criteria

### 13.1 Tsai-Wu (anisotropic quadratic)
It generalises Von Mises to an anisotropic material with different tensile and compressive strengths.
It postulates a **quadratic failure surface** in stress space:

$$\text{TW}=F_i\sigma_i+F_{ij}\sigma_i\sigma_j=1\;(\text{at failure})$$

The coefficients encode the measured strengths ($X_T,X_C$ = tension/compression along the bead;
$Z_T$ = bond between layers, the weak one; $S$ = shears):

$$F_1=\tfrac1{X_T}-\tfrac1{X_C}\;(\text{captures the T/C asymmetry}),\quad F_{11}=\tfrac1{X_TX_C},\quad F_{44}=\tfrac1{S_{YZ}^2},\quad F_{12}=-\tfrac12\sqrt{F_{11}F_{22}}$$

`TW < 1` safe, `= 1` failure. The linear term captures that the material behaves differently in
tension and compression; the quadratic term, the interaction between components.

### 13.2 Safety factor (exact quadratic solution)
By what factor $\lambda$ can the load be multiplied before failure? Since σ is linear in the load,
$\sigma\to\lambda\sigma$ in Tsai-Wu gives a quadratic equation in λ:

$$A\lambda^2+B\lambda-1=0,\quad A=F_{ij}\sigma_i\sigma_j\;(\text{quadratic}),\;B=F_i\sigma_i\;(\text{linear})$$
$$\boxed{\;\text{FoS}=\frac{-B+\sqrt{B^2+4A}}{2A}\;}$$

Since $A>0$ (a positive definite form), the discriminant $B^2+4A>0$ always ⟹ **no NaNs**. FoS = 2.15
⟹ "it carries 2.15× the current load".

### 13.3 Hashin (physical failure mode), adapted to 3D FDM
Tsai-Wu says *whether* it fails; Hashin says *how*, separating two mechanisms with axes 1 = bead
direction (strong), 2 = across the bead in the layer plane, **3 = Z = between layers** (the bond, the
weak link of FDM). With $\langle x\rangle_+=\max(x,0)$ (only tension pulls layers apart):

- **Bead fracture (fibre, direction 1):** $(\sigma_1/X_T)^2$ in tension, $(\sigma_1/X_C)^2$ in compression.
- **Delamination / matrix (3D):**
  $$\Big(\tfrac{\langle\sigma_2\rangle_+}{Y_T}\Big)^2+\Big(\tfrac{\langle\sigma_3\rangle_+}{Z_T}\Big)^2+\Big(\tfrac{\sigma_{12}}{S_{XY}}\Big)^2+\Big(\tfrac{\sigma_{13}}{S_{XZ}}\Big)^2+\Big(\tfrac{\sigma_{23}}{S_{YZ}}\Big)^2$$

The $(\sigma_3/Z_T)^2$ term is **key in FDM**: pulling along Z separates the layers even when the bead
itself is intact. Comparing both indices at the critical point, the engine reports the **failure
mode**: bead fracture or delamination (or infill damage when the infill governs). Checked numerically:
pure $\sigma_3=Z_T$ ⟹ delamination index = 1.0.

### 13.4 Von Mises and the part's safety factor
Each element mixes two phases: solid (walls and skin, in bead axes) and infill (in the axes of its
cell, with the laws from `homogenize.py`). **Walls and skin:** Tsai-Wu and Hashin with the stress in
the material, $\sigma_m=C_{fil}:\varepsilon$. **Infill:** macroscopic stress of the phase in the cell
axes, against the macroscopic strength of the cell in each mode (a quadratic criterion).

**Part FoS** (`failure.py`): the value in one element is singular next to an ideal support, and a
volume percentile depends on the size of the part and hides stress raisers. So $1/\mathrm{FoS}$ is
averaged over a sphere of critical radius ($2.5\,w$, a critical distance) and the worst value is
taken outside a zone next to the ideal supports, which is reported separately. The part FoS is the
lower of the two phases: walls and skin (the part loses its structure) or infill (first internal
damage).

## 14. Reactions = equilibrium check
**File:** `solve.py`, section 6 (joint audit).

The **residual** of the solved system:

$$\mathbf R=K\,U-F_{ext}$$

On the **free** DOFs, $R\approx0$ (that is what equilibrium imposed). On the **fixed** DOFs
(Dirichlet), $R$ is exactly the support **reaction force**. Summing R over the nodes of each support
gives its total reaction $(F_x,F_y,F_z)$. By Newton's third law, **reaction = applied load**: a global
equilibrium check that is independent of the solver. With reaction and area the joints are audited
(adhesive: stress against its limit; bolt: bearing and shear).

---

# PART VI — THE PIPELINE IN PRACTICE (how the software runs it)

`laminax.py run` validates the project (`settings.py`), runs the pre-checks (`checks.py`) and
then the three steps below. The guiding idea: **geometry comes from the STL; material comes from the
G-code**. They meet on the same mesh.

## 15. STEP 1 — `prepare_part.py` (geometry + material → cache)

**a) Mesh of the geometry (STL → tetrahedra).** CAD STLs come with poor triangles, so they are not
meshed as they are: `mesher.py` (an isolated subprocess, because pymeshlab/tetgen clash with
dolfinx) **remeshes the surface** uniformly with pymeshlab and **fills** it with good-quality
tetrahedra using tetgen. Several strategies are tried and only a mesh that is both **faithful** to the
STL (checked surface distance and volume) and **clean** (few poor tetrahedra) is accepted. If tetgen
rejects the STL (self-intersections the remeshing does not remove), **MeshFix** repairs it and it is
retried. The element size is set by `mesh.level` as a multiple of the **bead width** read from the
G-code (meshing finer than the printed bead makes no sense); tetgen coarsens the interior on its own,
so the homogenised infill comes out coarse at no cost (§6). If the STL is at a different scale from
the print, it is **scaled** to the real size.

**b) Material from the G-code.** `gcode.py` reads the E axis in its mode (M82 absolute / M83 relative)
and **linearises arcs** G2/G3; it deposits volume only on moves with XY travel (§5). A **mass
conservation check** compares the parser's volume with the one the slicer declares (it should be
~100 %). `material.py` builds the vf_wall/skin/infill map and the bead angle θ (double-angle trick,
§7.1) on a background grid, and **homogenises** it (§6).

**c) STL ↔ G-code alignment.** The STL and the G-code are in different frames (the slicer places the
part on the bed as it likes). The rotation is recovered by trying the **24 orthogonal orientations**
(a slicer only places parts orthogonally) that fit the bounding box, keeping the one with the best
overlap and refining it with **ICP**. If two orientations fit almost equally well (a nearly symmetric
part) the report warns. The material field is sampled on every tetrahedron in the aligned frame.
Everything is stored in the case cache in `.work/cases/` (mesh + vf/θ fields + metadata), keyed by
a fingerprint of the inputs.

## 16. STEP 2 — `solve.py` (FEM + failure → report)

It loads the cache, builds the **effective C** per cell (§6) and **rotates** it to the bead angle
(§7.2). It finds the boundary conditions by region — picked faces, an end of the bounding box, a box
or a cylinder (a bolt) — with an optional **normal filter** to keep one clean surface (e.g. only the
floor of a slot, not its walls; this makes the load mesh-independent). Forces in N become a pressure
by dividing by the real area. It builds the weak form (§8), assembles $K$ once and solves with the
**solver chain** (§11.3). It post-processes the stress in bead axes (§12), evaluates Tsai-Wu / FoS /
Hashin / Von Mises p99 (§13) and **checks equilibrium through the reactions** (§14). The JSON report
carries traceability (**engine version + SHA1 fingerprints** of the inputs) and honest warnings (a
saturated FoS is shown as "≥ 15"; coarse mesh near the critical point; bridged skin; ideal supports).

## 17. STEP 3 — `report.py` (pictures + PDF)

It renders 3D views (pyvista, off-screen): deformed displacement, Von Mises and Tsai-Wu (scale clipped
at p99, with a close-up of the critical point). It lays out a PDF report (reportlab): verdict (from PASSES
to FAILS), summary, load case, mesh, interpreted results, manufacturing (mass and print time
from `manufacturing.py`), convergence (if run), numerical appendices with traceability, and a
disclaimer.

## 18. Helper scripts (not the analysis; they check or extend it)

- **`convergence.py`** — remeshes at several sizes and tabulates displacement/FoS: shows that the
  result does not depend on the mesh.
- **`optimize.py`** — sweeps the **infill density** (scaling vf_infill in memory, without re-slicing)
  and finds the lowest infill that meets a target FoS → material vs FoS curve and % saved.
- **`checklist.py`** — quality control on what was produced: alignment, equilibrium, mesh quality,
  convergence and case identity (it re-solves nothing).
- **`regression.py`** — runs the examples end to end and checks the **invariants** that must never break
  (alignment < 2 mm, equilibrium < 1 %, finite results) and drift against `examples/reference.json`.
- **`gallery.py`** — regenerates the example results and the table in `examples/README.md`.
- **`verification/`** — the T1–T22 test bench against **analytical** solutions and engine invariants
  (independent of any calibration). See [VERIFICATION.md](VERIFICATION.md).

## 19. Internal knobs (environment variables, for debugging)
`LAMINAX_PC` (preconditioner), `LAMINAX_MAXIT`, `LAMINAX_LU_DOF_LIMIT`, `LAMINAX_KSP_MONITOR`,
`LAMINAX_FORCE_SOLID` (isolates the effect of the vf field), `LAMINAX_INFILL_SCALE` (used by
`optimize.py`), `LAMINAX_WORKDIR` (work folder).

---

# Verification vs. validation
- **Verification** ("am I solving the equations right?"): the `verification/` bench against
  **analytical** solutions — tension, locking (Timoshenko), rotation of C, thermal, a manufactured
  orthotropic solution (~1e-15), off-axis loading, a plate with a hole (Kirsch, Kt ≈ 3), and the engine
  invariants. Exact to machine precision where the solution is exact. See
  [VERIFICATION.md](VERIFICATION.md).
- **Validation** ("are they the right equations for reality?"): comparison with **published tests** in
  [VALIDATION.md](VALIDATION.md). Stiffness comes out
  within ±6 % for 10 of 13 coupons (9–19 % low with one filament); the failure load is less certain, which is why every report flags an uncalibrated
  material. Breaking your own parts and calibrating (`calibrate.py`) is what closes the gap.

# The three ideas in short
1. **Separate geometry (STL → conforming mesh) from material (G-code → effective C).**
2. **A continuous effective material:** orthotropic walls and skin along the bead + infill with the
   computed law of its cell, at a homogenisation scale decoupled from the mesh.
3. **A verified orthotropic FEM** (weak form = virtual work, order 2 against locking, CG + GAMG with
   rigid-body modes, fallbacks down to LU) + **anisotropic failure** (Tsai-Wu/Hashin) in bead axes,
   with mesh-stable metrics and an equilibrium check through the reactions.
