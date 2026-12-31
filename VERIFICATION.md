# LAMINAX — Verification of the engine

**Run:** `python verification/run_all.py` (all), or `python verification/run_all.py T1 T7-T12` (some).

## What this is (and what it is not)

**Verification** ≠ **validation**. This document answers *"does the engine solve its equations
correctly?"* by comparing its results with **exact analytical solutions** from elasticity theory and
with quantities known in advance — not with physical tests. It is therefore **independent of the
material calibration**: the material used has a fully known response, so any discrepancy is a
numerical error of the engine, not of the material.

**Validation** against published tests is in
[VALIDATION.md](VALIDATION.md).

> **How to read it:** where the analytical solution *lies in the element space* (polynomial fields
> with order-2 elements), the error must be at **machine precision** (~10⁻¹⁵). Where the solution has
> gradients that cannot be represented exactly (stress peaks, singularities), the error is a
> **discretisation** error and shrinks as the mesh is refined.

## Results

| # | Case | What it checks | Reference | Engine result | Error |
|---|------|----------------|-----------|---------------|-------|
| **T1** | Bar in uniaxial tension | Assembly + constitutive law + units (N/mm/MPa) | $u=\sigma L/E$, $\sigma_{xx}=\sigma$ | exact $u,\sigma$ | **1.3·10⁻¹³** |
| **T2** | Cantilever beam (bending) | Convergence to beam theory; measures *shear locking* | Timoshenko deflection | converges on refinement (order 2 ≈ 1 %) | O(h) → 0 |
| **T3** | Rotation of the stiffness C | Signs of the monoclinic couplings C₁₆/C₂₆/C₃₆ | 4th-order tensor rotation (einsum) | matches at every angle (0–90°) | **~2·10⁻¹⁶** |
| **T4** | Thermoelasticity | Thermal eigenstrain: a free block is not stressed | $\sigma\approx0$ (free expansion) | no false stress | O(h) → 0 |
| **T5** | Manufactured solution (MMS) | **The full rotated orthotropic operator** (quadratic field, θ = 30°) | imposed $u$, $f=-\nabla\!\cdot\sigma$ | recovers $u$ exactly | **4.2·10⁻¹⁵** |
| **T6** | Off-axis tension | Shear–extension coupling of the rotated material | **Independent** 4th-order rotation (numpy) | $\sigma_{xy}/\sigma_{xx}=0.141$ | **3.4·10⁻¹⁶** |
| **T7** | Plate with a hole (Kirsch) | Stress concentration $K_t\approx3$ | $\sigma_{\theta\theta}^{\max}=3\sigma$ | $K_t=2.87$ | **4.5 %** |
| **T8** | Material map and stiffness law | Synthetic G-code → density, mass, edges; admissible stiffness | density known in advance; λmin(C) > 0 | ρ ±5 %, mass ±2 % | ±5 % |
| **T9** | G-code → displacement | Full chain on a beam, with synthetic G-code at several densities | forced solid; G-code mass balance | solid +0.56 %; ρ ±5 % | ±1 % |
| **T10** | Part safety factor | Size invariance, stress raisers, supports; bar in tension; mesh | $Z_T A/F$ | unloaded volume does not change the FoS; bar −0.6 % | ±2 % |
| **T11** | Computed infill laws | FFT solver and the cell of each pattern | exact laminate; beam theory; measured and published cubic | exact laminate; cubic ±10 % | ±15 % |
| **T12** | Regions picked on the STL | Interface selection → mesh facets, also with a scaled STL | real face area | 115.0 of 115.0 mm² | ±5 % |
| **T13** | G-code reader against the slicer | OrcaSlicer and CuraEngine G-codes with known settings | slicer settings and mass balance | walls −5 % to +1 %; skins ±0.04 mm; pattern 14/15 | ±12 % |
| **T14** | Interface viewer format | 2×3×4 mm cube in tetrahedra | skin area and volume, neighbours, fields | area 52.0000 mm²; volume 24.0000 mm³ | 1e-4 |
| **T15** | Alternating skins as a two-ply laminate | Direction moments of known walls and skins | two bead plies per cell; C16 of a ±45 laminate; solid density | ±45 → +45 and −45; 0/90 → 0 and 90; C16 = 0 | 1e-6 |
| **T16** | Volume mesh reproduces the STL | ISO 527 coupon with long CAD triangles, no emergency repair | STL surface and volume | deviation < 0.05 mm, volume ±0.2 %, straight edge ±0.02 mm | 0.05 mm |
| **T17** | Inverse calibration of strengths | `calibrate.py` on a solid ASTM D638-IV coupon (CuraEngine) | an invented "measured" failure of 600 N | predicted again within ±1 %; only in-plane strengths change | ±1 % |
| **T18** | Bridged skin | Skin over gaps, detected layer by layer in synthetic G-code | known gaps and supports | full loss over wide gaps, none over solid or narrow gaps, none over print supports | exact |
| **T19** | Project settings | Validation, error messages and translation to the engine | the settings definition | every bad value caught with its path | — |
| **T20** | Command line end to end | `new → validate → run` on a synthetic beam | solid cantilever deflection | ~0.4 % (±10 % allowed); everything stays in the work folder | ±10 % |
| **T21** | Bad files and projects | Each is stopped **before** meshing, with a message and never a traceback | — | all caught | — |
| **T22** | Interface server | Local-only host, write header, settings schema, uploads, errors as messages | the CLI validation | same results as the command line | — |

T13 and T17 need CuraEngine and/or OrcaSlicer installed (they are skipped otherwise). Every test
generates the geometry and G-code it uses.

## Notes on method

- **T1–T2** exercise the isotropic core and the element (order 2 against locking). T2 is the case that
  led to quadratic elements: a linear element overestimates bending stiffness by 15–60 % depending on
  the mesh; order 2 gives ~1 % with far fewer unknowns.
- **T3** compares the engine's rotation of the stiffness matrix with a fourth-order tensor rotation
  computed **independently** (this is how an inverted sign in the monoclinic coupling was found and
  fixed).
- **T5 (MMS)** is the strongest test: a quadratic displacement field is chosen, UFL derives the body
  force $f=-\nabla\!\cdot\sigma(u)$ that produces it, and the problem is solved. Since the field lies
  in the order-2 element space, the engine must recover it **exactly** — and it does, to 4·10⁻¹⁵. It
  checks assembly, the orthotropic constitutive law and the rotation at once.
- **T6** confirms that a material with the bead at 30° produces the correct **shear–extension
  coupling** (pure tension creates shear), against an independent rotation in numpy.
- **T7** is the textbook case: it reproduces the Kirsch stress concentration. The small shortfall
  (2.87 vs 3.0) is a **discretisation** error — the peak is at a point — and approaches 3 on
  refinement.
- **T8–T9** exist because T1–T7 start from a given material and never run the G-code → material →
  stiffness chain: a solid part once came out 65 % too soft with everything else green.
- **T16** exists because a 0.46 mm notch left by an emergency repair of the surface decided the FoS of
  a coupon. The mesher now only accepts meshes that are faithful to the STL and clean.
- **T19–T22** check the user-facing layer: settings, command line, pre-checks and the interface. A
  wrong input must end in a clear message that names the setting, never in a traceback.

The examples in [`examples/`](examples/) add a regression check on whole parts (`python regression.py`):
alignment, equilibrium, finite results, deposited mass, and drift against stored reference values.

## Local infill sensitivity on the T9 beam

Run `python verification/infill_sensitivity.py` on one MPI rank. The example uses a 2.5 mm
surface edge target. Add `--edge-mm 2.0` to repeat it on a finer mesh.

For a fixed load $f$ and a clamped end, compliance is $J=f^T u$. Its derivative with respect
to local infill density $\rho$ is $-u^T(\partial K/\partial \rho)u$. The example reuses the
mechanical displacement and differentiates the stiffness form with the mesh, walls, skins
and toolpath directions held fixed. **Lower compliance means a stiffer beam under this load.**
The safety factor used by `optimize.py` can still decrease.

The script generates G-code at 15% and 30% nominal infill. It skips solid cells and only
perturbs local densities that stay inside one segment of the log-log law for both steps
of ±0.001. At the root, middle and tip, it compares the predicted derivative with centred
differences from fresh solves. The relative error must be below 0.1%.

Each cell's mass change per unit density is its available core fraction times its volume
times the filament density. The script checks this calculation by integrating the mass of
the whole beam before and after each regional change. It then moves a small amount of infill
from the least to the most effective third per gram, checks that mass is conserved and
verifies that compliance falls. Reversing the transfer must increase compliance.

## Conclusion

The numerical core of LAMINAX is **verified against elasticity theory** to machine precision in the
cases with an exact solution, and within engineering tolerances in the cases with stress
concentrations. The engine **solves the equations it sets up correctly**.

What separates "mathematically correct" from "predicts reality" is the **material calibration** (the
moduli, strengths and infill laws against physical tests of a specific material and printer). See
[VALIDATION.md](VALIDATION.md) and `calibrate.py`.
