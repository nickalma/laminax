# User guide

This guide takes one part from the slicer to a report you can trust, and explains what each warning
in the report means. For every setting see [settings.md](settings.md); for the physics, [THEORY.md](../THEORY.md).

## 1. What you need

- The **STL** of the part, the one you sliced.
- The **G-code** your slicer produced from it, with the settings you print with. Cura and the
  OrcaSlicer family (Orca, Bambu Studio, Elegoo…) are tested.

Slice without a brim or skirt if you can: they are ignored, but they make the alignment work harder.
Supports are fine; they are not part of the part.

The STL and the G-code do not need to share a frame: LAMINAX finds the rotation (in 90° steps, as
slicers place parts), the position and the scale between them. They must be the **same part**.

## 2. Create the project

```bash
python laminax.py new my_part --stl my_part.stl --gcode my_part.gcode
```

This writes `my_part.laminax.json`. Or use the interface (`python laminax.py gui`): **New case**,
upload both files, and every setting is a form field with its help.

Two advanced geometry settings are worth knowing:

- `geometry.orient_as_printed` shows the results in the printer frame (Z = build direction) instead
  of the STL frame. The analysis is the same either way: the material always comes from the G-code
  with the layers as printed. Regions and forces stay in STL coordinates in both cases.
- `geometry.rotation_z_deg` forces the rotation about Z when the part is nearly symmetric and the
  report says the orientation is ambiguous (§6).

## 3. Supports and loads

Every region is given in **STL coordinates** (what your CAD and the interface show), even when the
part was rotated or scaled to match the print.

| Region | Use it for |
|---|---|
| `faces` (picked in the interface) | the most precise: exactly the faces you click |
| `cylinder` (`center`, `radius`, `axis`) | screw and pin holes: set the radius slightly larger than the hole |
| `box` (`min`, `max`) | a flat area, e.g. the top of a shelf arm; add `"normal"` to keep only faces looking one way |
| `end` (`X_min`…`Z_max`) | the end of a bar or beam; only for a real flat end, not an edge or corner |

Good practice:

- **Add a `normal` filter to box loads.** A box that catches faces facing different ways spreads the
  force over all of them, and the result then depends on the mesh. The report warns ("poorly defined
  load").
- **Supports are rigid.** A support fixes the faces completely, which is stiffer than any real
  screw or clamp. Stress right next to a support is not reliable; the report gives it separately
  ("FoS within 3 mm of the supports") and leaves it out of the part FoS.
- **Boxes that cut a feature partly.** A box only takes the faces entirely inside it, so the area of a
  support that slices through a hook or a rib changes with the mesh. Prefer picked faces there.
- **Joints.** `adhesive` and `bolt` supports are still fixed, but the report checks the bond stress or
  the bearing and bolt shear against the limits you give.
- **Force** is the total in newtons, spread evenly over the region (`force_N: [Fx, Fy, Fz]`).

`python laminax.py validate my_part.laminax.json` checks the project, the files and the regions,
and prints the memory the analysis will need, before any meshing.

## 4. Run

```bash
python laminax.py mesh my_part.laminax.json   # optional: mesh and read the material only
python laminax.py run  my_part.laminax.json
```

`mesh` does not need supports or loads; use it to look at the mesh and the material map in the
interface before setting up the load case. The mesh and the material are cached, so changing only
the loads re-runs in seconds.

Results go to `.work/projects/<name>/` (or `results.output_dir`):

| File | What it is |
|---|---|
| `report.pdf` | the report |
| `results_report.json` | every number in the report, with the warnings |
| `results.vtu`, `results.xdmf` | fields for ParaView |
| `render/` | the pictures used in the report |

## 5. Reading the results

- **Verdict**, against your target (`results.target_safety_factor`):
  - *PASSES*: walls, skin and infill reach it. *(MARGINAL)* if walls and skin do so by less than 10 %.
  - *PASSES WITH RESERVATIONS*: walls and skin reach it, the infill does not.
  - *BELOW TARGET*: walls and skin carry the load, with less margin than asked.
  - *FAILS*: the safety factor of walls and skin is below 1.
- **Safety factor (FoS).** How many times the load could grow before the first failure, by Tsai-Wu. It
  is given separately for **walls and skin** (the part loses its structure) and **infill** (first
  internal damage); the part FoS is the lower. It is averaged over a small critical distance, so a
  single sharp corner does not decide it. It still moves by up to about 8 % between similar meshes, so
  do not read much into its second decimal. "≥ 15" means saturated: the part is far from failing.
- **Failure mode** at the critical point: bead fracture or delamination (layers separating). In FDM
  delamination usually governs whenever the load pulls the layers apart.
- **Estimated failure load** = applied load × FoS.
- **Displacement** is the most reliable output: stiffness came out within ±6 % in 10 of 13 published
  coupons, and 9–19 % too low in the three of one filament ([VALIDATION.md](../VALIDATION.md)).

## 6. Warnings and what to do about them

| Warning | Meaning | What to do |
|---|---|---|
| Uncalibrated material | strengths come from the literature; failure loads can be off by −45 %…+20 % | calibrate your filament (§7) or keep a generous target FoS |
| Ambiguous orientation | the part is nearly symmetric and two orientations fit the G-code equally | check the material map in the interface; set `geometry.rotation_z_deg` if it is wrong |
| Poorly defined load | the region catches faces facing different ways | add a `normal`, or pick faces |
| Mesh coarse for the critical radius | elements are large next to the critical point; the FoS may be optimistic | run again with `mesh.level fine`, or `custom` with the edge size the warning suggests |
| Mesh quality | a few poor tetrahedra | only matters if they sit at the critical point |
| Bridged skin | part of the skin was printed over a gap and is treated as carrying almost nothing | a cautious assumption; run with `print.bridge_skin` off to see the upper bound |
| FoS near the supports | the stress next to a rigid support is not reliable | look at how the part is really held; a softer support would spread it |
| No convergence study | the result was not repeated on a second mesh | turn on `mesh.check_convergence` for final numbers |
| High risk / little margin | the part FoS is low | reinforce (more walls, more infill, better orientation) or reduce the load |

Every report also runs its own checks: alignment STL ↔ G-code, equilibrium (reactions = load), finite
results and solver convergence. If one fails, the quality check at the end of the log says
the report is not ready.

## 7. Calibrating your material

The weak point of a printed part, the bond between layers, depends on your filament, printer and
settings. A few tensile coupons of your own fix that:

```bash
python calibrate.py --template                      # writes calibration/tests.json to fill in
python calibrate.py --tests calibration/tests.json  # fits the strengths and writes a material
```

Coupons printed flat set the in-plane strengths; coupons printed standing set the strengths between
layers. Each coupon is simulated with its own STL and G-code, so the walls, skins and radii of a real
coupon are accounted for. Each coupon entry points to the `engine_config.json` that `laminax.py run`
writes in the coupon project's results folder. The calibrated material drops the "uncalibrated"
warning. Your test files stay in `calibration/`, which git ignores.

## 8. Finding the lightest infill

Once a part works, `optimize.py` sweeps the infill density without re-slicing (walls and skin stay
as printed) and finds the lightest infill that still meets the target FoS:

```bash
python optimize.py --config .work/projects/my_part/engine_config.json --mat materials/pla.json --fos 2.0
```

It writes a chart and a short PDF to `.work/results/`. Very low densities do not print reliably,
so the recommendation never goes below `--recommended-infill-pct` (10 % by default; Grid needs about
15 %). Re-slice at the recommended density and run the part again to confirm.

## 9. Memory and disk

`validate` and the interface show the memory a run needs, for meshing and for solving, against your
RAM. The mesh size is capped per level (`coarse` 60 k, `normal` 150 k, `fine` 450 k tetrahedra); a
normal run of a palm-sized part takes 1–2.5 GB and under a minute.

Everything LAMINAX writes is in `.work/` (or `$LAMINAX_WORKDIR`); the cache is capped at 2 GB.
`python laminax.py clean` deletes the caches and loose results; `clean --all` also deletes your projects.

## 10. When something goes wrong

- Errors are messages, never Python tracebacks; the details go to `.work/last_error.log`. Please
  attach that file when you report a bug.
- **"High alignment error"** between STL and G-code: they are probably not the same part, or the STL is
  in other units (inches).
- **The mesher gives up**: the STL may have holes or self-intersections it cannot repair. Re-export it
  from CAD, or repair it in your slicer, and try again.
- **The solver does not converge**: usually a support is missing and the part can move freely.
