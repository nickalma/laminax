# Changelog

All notable changes are listed here. The project follows [semantic versioning](https://semver.org).

## [1.0.0] — 2026-12-18

### Added
- Project files (`*.laminax.json`) with the sections of a classic FEA pre-processor: geometry, print,
  material, mesh, boundary conditions, solver, results. Every setting is defined once in `settings.py`, with
  validation that reports every problem at once.
- Command line: `laminax.py new | validate | run | mesh | gui | settings | materials | clean`. `mesh` only meshes the part and reads its material.
- A single work folder (`.work/` or `$LAMINAX_WORKDIR`) for meshes, cache (capped at 2 GB), results and
  compiled kernels.
- Continuous integration on Linux and macOS, including a regression run on the examples.
- Three example parts in `examples/` (shelf bracket, wall hook, lever arm), generated from scratch by
  `examples/make_examples.py` and covered by the MIT licence, with their projects, G-code from CuraEngine
  and OrcaSlicer and stored results. The interface lists them under *Open case… → Examples*.
  `gallery.py` regenerates their results table and `examples/reference.json`; `regression.py` checks the
  engine against it.
- Documentation in English: a user guide (`docs/guide.md`), `THEORY.md`, `VERIFICATION.md` (now
  covering T1–T22) and `VALIDATION.md`.
- Pre-checks before meshing (`validate` and `run`): unreadable or empty STL, G-code without extrusions,
  in inches or without feature comments, STL and G-code of different parts (rotation- and scale-invariant
  shape comparison), picked faces that no longer exist, regions that miss the part, multi-extruder prints,
  and a memory estimate against the computer's RAM.
- Unexpected errors print a short message and save the details to `.work/last_error.log` instead of a
  traceback (`LAMINAX_DEBUG=1` shows it).

- New local interface built on the project files: each case is a folder with `project.laminax.json`, the
  STL and the G-code, and runs through the same path as `laminax.py run`. Settings panels are generated
  from the settings definition (units, help, restore default, Advanced toggle), validation and pre-check
  messages appear next to their field, regions can be faces, box, cylinder or end with a `normal` filter,
  joints can be ideal, adhesive or bolted, thermal ΔT can be set, the memory estimate is shown against
  the RAM, and the engine log streams into the page without tracebacks.
- Tests for the interface server (T22).
- Results viewer in the style of a post-processor: dark render view, orientation axes, vertical scalar
  bar with the data range, view buttons along ±X, ±Y and ±Z, grouped display properties (colouring, warp
  by displacement, slice, threshold), Turbo, Jet and Inferno colour maps, and a PNG export that includes
  the axes and the scalar bar.
- The interface uses IBM Plex Sans and Plex Mono, the typefaces of the PDF report.

### Changed
- Everything the user sees is in English: interface, engine output, quality checklist and PDF reports.
- The PDF report no longer has client and company fields: `results.report_title` and
  `results.report_author` replace them, and the manufacturing section shows mass and print time only.
- Advanced engine options are project settings instead of environment variables (the variables still work
  as developer overrides).
- Tests generate their own geometry and G-code; no example parts are needed.
- Meshing (`laminax.py mesh`, the Mesh button) no longer needs supports and loads; only running does.

### Fixed
- The failure mode in the JSON report said "none" whenever the part held the load, even at FoS 1.1. It now
  always says how the part would start to fail (bead fracture, delamination or infill damage), in English.
- The thermal load help said "uniform temperature change"; it is a linear gradient in height (warping).
- tetgen left `_skipped.face`/`_skipped.node` in the current folder; they now go to the work folder and
  are removed.
- `calibrate.py` wrote its `calibration/` folder outside the repository, in its parent folder. It is
  now inside the repository and ignored by git.
- `calibrate.py`, `optimize.py` and the optimisation report speak English; the report no longer says
  "from 8.9 g to 8.9 g, 0 % less" when the printed infill is already the lightest.
- `slice_part.py` reported the placeholder print time of CuraEngine's header; it now reads the real one.
- When more than 10 % of the skin was printed over a gap (bridging), the report did not say that this
  cautious assumption drives the result. It now warns and points to `print.bridge_skin` to see the
  upper bound (a drone arm with 24 % bridged skin: FoS 1.4 with it, 3.1 without).
- STLs made of long sliver triangles (common in some CAD exports) could give a mesh true to the shape but
  with 1–2 % degenerate tetrahedra, on which the solver did not converge. The mesher now also requires
  a clean mesh (at most 0.5 % poor tetrahedra) and has a remeshing strategy bound to the original
  surface for these files. Found on a door stopper exported with 1615 slivers out of 1800 triangles.
- The coarse-mesh warning suggested a `mesh.surface_edge_mm` that could be larger than the current one;
  it now scales the current surface edge down. Solver failure messages are in English and point to the
  mesh quality.
- Reading the material from a long G-code used far more memory than needed (4.1 GB for a 190 mm hanger
  with 4 million samples); compact index types and freeing temporaries bring it to 2.5 GB with identical
  results. The memory pre-check now also estimates this meshing peak, not only the solve.
- The infill pattern saved by the Cura application (`;SETTING_3` lines) was not read.
- Box, cylinder and end regions, the `normal` filter and load directions were applied in the mesh frame,
  which differs from the STL frame shown in the interface when `geometry.orient_as_printed` is on or the
  part was printed at another scale. They are now always in STL coordinates, and reactions are reported
  in the same frame.
- A part that carries the load but below the target safety factor (1 ≤ FoS < target) was labelled FAILS;
  it is now BELOW TARGET in the interface and the PDF report, with a matching recommendation.
- An `end` region on a part whose bounding-box face is only an edge or a corner (a rotated STL) acted on
  a point; the pre-checks now stop it with a clear message.
- The bolt joint check used the radius of the last support in the list instead of its own, so with several
  supports a bolt could go unchecked.
