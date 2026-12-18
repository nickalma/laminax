# Project settings

A LAMINAX project is a `*.laminax.json` file. Every setting below is optional unless marked *required*;
an empty (`null`) value means *automatic*. Basic settings are shown by default in the interface;
advanced ones appear with the **Advanced** toggle. `python laminax.py validate` checks a project and
lists every problem at once.

<!-- The table is generated from ajustes.py (`python laminax.py settings --write-docs`). Do not edit it by hand. -->
| Setting | Level | Type | Default | Unit | Description |
|---|---|---|---|---|---|
| `geometry.stl` | basic | path | required |  | Part geometry (STL). Its shape is meshed as is. |
| `geometry.orient_as_printed` | advanced | bool | false |  | Rotate the results to the printer frame (Z = build direction) instead of the STL frame. |
| `geometry.rotation_z_deg` | advanced | float | auto | deg | Force the STL to G-code rotation about Z. Empty = detected automatically. |
| `print.gcode` | basic | path | required |  | G-code of the same part, as sliced. The material is read from it. |
| `print.infill_pattern` | advanced | enum (auto / grid / rectilinear / lines / gyroid / honeycomb / cubic / triangles) | "auto" |  | Infill pattern. 'auto' reads it from the G-code. |
| `print.gcode_resolution_mm` | advanced | float | 0.2 | mm | Sampling step along each extrusion move. |
| `print.material_resolution_mm` | advanced | float | 1.0 | mm | Voxel size of the deposited-material map. |
| `print.homogenization_scale_mm` | advanced | float | 3.0 | mm | Averaging length for the deposited material (about one infill cell). |
| `print.bridge_skin` | advanced | bool | true |  | Skin printed over a gap (bridging) loses most of its stiffness. Turn off to treat all skin as sound. |
| `print.bridge_skin_law` | advanced | vector3 | [0.6, 1.3, 23.0] | mm | Bridging law [a0, a1, a_r]: no loss below a half-span a0, full loss above a1; layers above recover with a_r. |
| `print.treat_as_solid` | advanced | bool | false |  | Ignore the G-code structure and treat the part as fully solid (what a conventional FEA does). For comparison only. |
| `print.infill_stiffness_scale` | advanced | float | 1.0 |  | Multiplier on the infill stiffness. For sensitivity studies; leave at 1. |
| `material.name` | basic | text | "pla" |  | Material from the library (MATERIALES/<name>.json) or a path to a material file. |
| `mesh.level` | basic | enum (coarse / normal / fine / custom) | "normal" |  | Mesh density. 'custom' uses the edge size below. |
| `mesh.element_order` | advanced | int (1 / 2) | 2 |  | 2 = quadratic elements (accurate in bending). 1 = linear (fast preview, too stiff in bending). |
| `mesh.surface_edge_mm` | advanced | float | auto | mm | Target element edge on the surface. Used only with level 'custom'. |
| `mesh.max_elements` | advanced | int | auto |  | Upper limit on the number of elements, to protect memory. Empty = set by the level. |
| `mesh.check_convergence` | advanced | bool | false |  | Repeat the analysis with edges ×1.5 and report how much the result changes. |
| `solver.method` | advanced | enum (auto / gamg / hypre / jacobi / lu) | "auto" |  | Linear solver. 'auto' tries iterative (GAMG) first and falls back to others if it does not converge. |
| `solver.max_iterations` | advanced | int | 1000 |  | Iteration limit for the iterative solver. |
| `solver.direct_dof_limit` | advanced | int | 250000 |  | Largest problem (degrees of freedom) solved with the direct solver; above it, memory runs out. |
| `solver.hypre_dof_limit` | advanced | int | 300000 |  | Largest problem for the BoomerAMG fallback. |
| `solver.rigid_body_modes` | advanced | bool | true |  | Give the solver the rigid-body modes (faster, more robust convergence). |
| `solver.void_stiffness` | advanced | float | 1e-06 |  | Stiffness left in empty cells, as a fraction of solid. Keeps the system solvable. |
| `solver.show_residual` | advanced | bool | false |  | Print the residual at every iteration. |
| `results.target_safety_factor` | basic | float | 2.0 |  | Safety factor the part must reach. The verdict compares against it. |
| `results.pdf_report` | basic | bool | true |  | Write a PDF report. |
| `results.report_title` | advanced | text | "" |  | Title on the PDF report. Empty = project name. |
| `results.report_author` | advanced | text | "" |  | Author on the PDF report. |
| `results.output_dir` | advanced | path | auto |  | Folder for results. Empty = LAMINAX work folder (.trabajo/projects/<name>). |
<!-- end of generated table -->

## Boundary conditions

```json
"boundary_conditions": {
  "supports": [ { "name": "...", "region": {...}, "joint": { "type": "ideal" } } ],
  "loads":    [ { "name": "...", "region": {...}, "force_N": [Fx, Fy, Fz] } ],
  "thermal":  { "enabled": false, "delta_T_C": -40.0 }
}
```

At least one support is required. A load's force is spread uniformly over its region, in newtons.

### Regions

| `type` | Fields | Selects |
|---|---|---|
| `faces` | `triangles`: list of STL triangle indices | exactly those STL triangles (what the interface writes when you pick faces) |
| `box` | `min`, `max`: corners `[x, y, z]` in mm | mesh faces inside the box |
| `cylinder` | `center` `[x, y, z]`, `radius` (mm), `axis` (`X`/`Y`/`Z`) | mesh faces inside the cylinder (e.g. a bolt hole) |
| `end` | `face`: `X_min`, `X_max`, `Y_min`, `Y_max`, `Z_min` or `Z_max` | the faces at that end of the bounding box |

Any region may add `"normal": "+Z"` (or `-Z`, `±X`, `±Y`) to keep only faces looking that way — for
example the floor of a slot but not its walls. Coordinates are in the STL frame, in mm.

### Joints (supports only)

| `type` | Extra fields | Meaning |
|---|---|---|
| `ideal` | — | fully fixed |
| `adhesive` | `tensile_limit_MPa`, `shear_limit_MPa` | fixed; the report checks the bond stresses |
| `bolt` | `bearing_limit_MPa`, `shear_limit_N` | fixed; the report checks bearing and bolt shear |

### Thermal load

`thermal.enabled` adds a temperature change on top of the loads, using the material's thermal
expansion coefficients. It models warping: the change grows linearly with height, from 0 at the bed
to `delta_T_C` (°C) at the top of the part.
