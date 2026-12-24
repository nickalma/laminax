# LAMINAX

[![tests](https://github.com/nickalma/laminax/actions/workflows/tests.yml/badge.svg)](https://github.com/nickalma/laminax/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Finite-element analysis of FDM 3D-printed parts, as they were actually printed.**

A conventional FEA treats a printed part as a solid block. It is not: it is walls, skins and infill,
laid down bead by bead, much weaker between layers than along them. LAMINAX reads the **G-code** the
slicer produced and builds the material from it — where each wall, skin and infill line really is,
which way the beads run, how dense the infill is and which pattern it uses — then solves the part
with FEniCSx.

- **Geometry from the STL**, meshed with clean quadratic tetrahedra.
- **Material from the G-code**: deposited volume and bead direction, sampled on the mesh; infill
  stiffness and strength computed per pattern from its repeating cell, not fitted to tests.
- **Results**: displacement, stresses, a safety factor split into walls & skins / infill, the
  critical point, reaction forces, a PDF report and a `.vtu` file for ParaView.
- **Local and private**: a browser interface served from your own machine; nothing is uploaded.

<p align="center"><img src="examples/shelf_bracket/tsai_wu.png" width="520" alt="Tsai-Wu failure index of a printed shelf bracket"><br>
<sub>A bracket printed standing on its arm, 150 N on the shelf: safety factor 1.11. The first
failure is predicted at about 167 N, between layers at the top of the gusset (<a href="examples/">examples</a>).</sub></p>

> **Status:** 1.0.0, first public version. Stiffness is validated against published tests; strength needs a calibrated material (see [Accuracy](#accuracy)).

## Install

LAMINAX runs on **macOS** and **Linux** (on Windows, use WSL2 with Ubuntu). It needs
[conda](https://conda-forge.org/download/) (Miniforge recommended); everything installs into one
environment, and results and caches stay in the repository folder.

```bash
git clone https://github.com/nickalma/laminax.git
cd laminax
conda env create -f environment.yml
conda activate laminax
python laminax.py --version
```

On a Linux computer without a screen (a server, a container), also run `sudo apt install libosmesa6` so
the report can include its 3D views; without it the report is written without them.

## Quick start

Try one of the bundled [examples](examples/) first:

```bash
python laminax.py run examples/wall_hook/wall_hook.laminax.json
```

The PDF report and the results land in `.work/projects/wall_hook/`. Then your own part:

```bash
python laminax.py new bracket --stl bracket.stl --gcode bracket.gcode
# edit bracket.laminax.json: supports, loads, material
python laminax.py validate bracket.laminax.json
python laminax.py run bracket.laminax.json
```

`python laminax.py mesh bracket.laminax.json` only meshes the part and reads its material, without
solving: useful to check the mesh before setting up the load case.

The STL and the G-code must be the **same part, sliced as printed**. Scale and rotation between them
are detected automatically.

### The interface

`python laminax.py gui` (on macOS you can double-click `LAMINAX.command`) and open
<http://127.0.0.1:8765>. It only listens on your own computer.

- Each case is a normal project: a folder `.work/projects/gui/<name>/` with `project.laminax.json`
  and the uploaded `part.stl` and `part.gcode`. You can open that file with the command line too.
- The settings follow the project sections (Geometry → Print → Material → Mesh → Boundary conditions →
  Solver → Results). Each field shows its unit, help on the **?** and a **↺** to restore the default.
  **Advanced** shows the advanced settings too, as in a slicer.
- Problems from validation and the pre-checks appear next to the field they belong to.
- Supports and loads: pick faces on the part, or use a box, a cylinder or a bounding-box end, optionally
  filtered by the direction the face looks at. Joints can be ideal, adhesive or bolted, and a temperature
  change can be added.
- Before running it shows the memory the analysis needs against your RAM. The engine output streams into
  a log panel; errors never show a Python traceback (details go to `.work/last_error.log`).
- Results are shown in 3D (FoS, stresses, displacement, the material read from the G-code) with the PDF
  report, a ParaView file and a CSV to download.

## The project file

A project is one JSON file with the sections of a classic FEA pre-processor. Only `geometry.stl` and
`print.gcode` are required; everything else has a sensible default.

```json
{
  "name": "bracket",
  "geometry": { "stl": "bracket.stl" },
  "print":    { "gcode": "bracket.gcode" },
  "material": { "name": "pla" },
  "mesh":     { "level": "normal" },
  "boundary_conditions": {
    "supports": [{ "name": "wall", "region": { "type": "end", "face": "X_min" } }],
    "loads":    [{ "name": "shelf", "region": { "type": "box", "min": [40, 0, 20], "max": [60, 20, 22], "normal": "+Z" },
                   "force_N": [0, 0, -200] }]
  },
  "results": { "target_safety_factor": 2.0 }
}
```

`python laminax.py settings` lists the basic settings with their defaults and help;
`settings --all` adds the advanced ones (solver, material sampling, bridging law…).
Regions can be STL triangles picked in the interface (`faces`), a `box`, a `cylinder` or a bounding-box
`end`, optionally filtered by the direction the face looks at (`normal`).

## Accuracy

Compared with published tests from three laboratories (details in [`VALIDATION.md`](VALIDATION.md)):

| | Result |
|---|---|
| Tensile stiffness vs infill (2 labs, 13 specimens) | within −5 % / +6 % in 10 of 13; −9 % to −19 % in the three of one filament |
| Bending stiffness, 0–100 % infill (15 beams, one laboratory) | within −5 % / +6 % with the filament maker's modulus; the bridged-skin law was fitted on 9 of them and checked on the other 6. A second bending data set does not match ([details](VALIDATION.md#3-bending)) |
| Strength with a literature material | 57 % to 120 % of the measured value, depending on filament and printer |

**Stiffness can be predicted from the G-code. Strength cannot without data for your filament on your
printer**: the weak point is the bond between layers, which depends on the printing process. Until the
material is calibrated with a few specimens (`calibrate.py`), treat the safety factor as indicative —
the report and the interface say so.

**Limits.** The analysis is linear and static: no yielding, creep, fatigue, impact or buckling. Supports
are perfectly rigid. The material library only contains PLA; other filaments need your own material file.

The solver itself is checked against analytical solutions (tension, bending without locking,
rotated orthotropy, thermal strain, a manufactured solution, the Kirsch plate…):

```bash
python verification/run_all.py T1 T3 T4 T7-T12 T14-T16 T18-T22   # ~10 min; all of it takes longer
python regression.py                                              # the examples against their reference
```

See [`VERIFICATION.md`](VERIFICATION.md) for what each test checks.

## Supported slicers

G-code from **Cura** and the **OrcaSlicer** family (Bambu Studio, Orca, Elegoo…) is tested. PrusaSlicer
writes the same format and should work, but is not tested. A slicer is **not** needed to run analyses — only some validation tests
call CuraEngine or OrcaSlicer, and they are skipped when not installed (`slicers.py` says where they
are looked for).

## Documentation

| | |
|---|---|
| [`docs/guide.md`](docs/guide.md) | user guide: setting up a case, choosing regions, reading the report and its warnings |
| [`docs/settings.md`](docs/settings.md) | every project setting |
| [`examples/`](examples/) | three ready parts with their results |
| [`THEORY.md`](THEORY.md) | the physics and the numerics, derived from first principles |
| [`VERIFICATION.md`](VERIFICATION.md) | the test bench against analytical solutions |
| [`VALIDATION.md`](VALIDATION.md) | comparison with published tests |
| [`CHANGELOG.md`](CHANGELOG.md) | what changed |

## Disk use

Everything LAMINAX generates (meshes, the case cache capped at 2 GB, results, compiled kernels) goes to
`.work/` inside the repository, or to `$LAMINAX_WORKDIR`. `python laminax.py clean`
deletes the caches and loose results; `clean --all` also deletes your projects in `.work/projects/`,
including the ones made in the interface.

## Repository layout

The code is written in Spanish; everything you see (interface, messages, settings, docs) is in English.

| | |
|---|---|
| `laminax.py` | command line |
| `settings.py` | every project setting, defined once: validation, help, defaults |
| `prepare_part.py`, `mesher.py` | STL → mesh, G-code → material map |
| `gcode.py`, `material.py`, `infill.py`, `homogenize.py` | G-code reader, material map, infill laws |
| `solve.py`, `constitutive.py`, `failure.py` | FEM solve, orthotropic constitutive model, failure |
| `report.py`, `checklist.py` | PDF report, result sanity checklist |
| `gui/` | local web interface (Python `http.server` + three.js) |
| `materials/` | material library |
| `verification/`, `validation/` | analytical tests and validation against published tests |
| `examples/`, `gallery.py`, `regression.py` | example parts, their results table and the regression check |

## Disclaimer

LAMINAX is research software provided **as is, without warranty of any kind** (see the license). Its
results are estimates from a numerical model; they are not a certification and do not replace physical
testing or the judgement of a qualified engineer. Do not rely on them alone for parts whose failure could
injure people or damage property. The authors accept no liability for any use of the software or its
results.

## License

MIT — see [`LICENSE`](LICENSE). Bundled fonts and three.js keep their own licenses
([`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)). LAMINAX's own code is MIT, but it needs packages under
the GPL and AGPL (gmsh, pymeshlab, TetGen, pymeshfix): check their terms before you redistribute it
together with them or offer it as a network service.
