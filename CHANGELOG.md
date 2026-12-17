# Changelog

All notable changes are listed here. The project follows [semantic versioning](https://semver.org).

## [Unreleased] — 1.0.0

### Added
- Project files (`*.laminax.json`) with the sections of a classic FEA pre-processor: geometry, print,
  material, mesh, boundary conditions, solver, results. Every setting is defined once in `ajustes.py`, with
  validation that reports every problem at once.
- Command line: `laminax.py new | validate | run | gui | settings | materials | clean`.
- A single work folder (`.trabajo/` or `$LAMINAX_WORKDIR`) for meshes, cache (capped at 2 GB), results and
  compiled kernels.
- Continuous integration on Linux and macOS.
- Pre-checks before meshing (`validate` and `run`): unreadable or empty STL, G-code without extrusions,
  in inches or without feature comments, STL and G-code of different parts (rotation- and scale-invariant
  shape comparison), picked faces that no longer exist, regions that miss the part, multi-extruder prints,
  and a memory estimate against the computer's RAM.
- Unexpected errors print a short message and save the details to `.trabajo/last_error.log` instead of a
  traceback (`LAMINAX_DEBUG=1` shows it).

### Changed
- Advanced engine options are project settings instead of environment variables (the variables still work
  as developer overrides).
- Tests generate their own geometry and G-code; no example parts are needed.

### Fixed
- The infill pattern saved by the Cura application (`;SETTING_3` lines) was not read.
