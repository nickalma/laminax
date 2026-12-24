# Third-party notices

LAMINAX is MIT-licensed (see `LICENSE`). It ships these files from other projects, each under its own license:

| Component | Files | License |
|---|---|---|
| [three.js](https://threejs.org) r160 | `gui/static/vendor/three.module.min.js`, `gui/static/vendor/OrbitControls.js` | MIT, © 2010-2023 three.js authors — see `gui/static/vendor/LICENSE` |
| [IBM Plex](https://github.com/IBM/plex) Sans and Mono | `assets/fonts/*.ttf` | SIL Open Font License 1.1, © 2017 IBM Corp. — see `assets/fonts/OFL.txt` |

Runtime dependencies (FEniCSx/dolfinx, PETSc, gmsh, pymeshlab, TetGen, PyVista, VTK, ReportLab, NumPy, SciPy,
Matplotlib, Pillow, petsc4py, mpi4py, pymeshfix) are installed separately through `environment.yml` and are not redistributed here.
Some of them are copyleft: the TetGen library bundled in the `tetgen` package and `pymeshfix` are AGPLv3, `pymeshlab`
is GPLv3 and `gmsh` is GPLv2+. FEniCSx (dolfinx, UFL) is LGPLv3 or later. LAMINAX's own code stays MIT; if you redistribute LAMINAX *together with* those
packages (for example as a bundled installer), that bundle must follow their terms.
