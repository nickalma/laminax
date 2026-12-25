<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo_white.png">
    <img src="assets/logo_color.png" width="84" alt="">
  </picture>
</p>
<h1 align="center">LAMINAX</h1>
<p align="center"><b>Will your 3D print hold? Structural analysis (FEA) from the G-code you actually print.</b></p>
<p align="center">
  <a href="https://github.com/nickalma/laminax/actions/workflows/tests.yml"><img src="https://github.com/nickalma/laminax/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <a href="https://github.com/nickalma/laminax/releases"><img src="https://img.shields.io/github/v/release/nickalma/laminax?color=2A9DA8" alt="release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="license: MIT"></a>
  <img src="https://img.shields.io/badge/runs%20on-macOS%20%7C%20Linux%20%7C%20WSL2-555" alt="runs on macOS, Linux and WSL2">
</p>
<p align="center">
  <a href="#install">Install</a> · <a href="#quick-start">Quick start</a> · <a href="examples/">Examples</a> · <a href="#how-accurate-is-it">Accuracy</a> · <a href="docs/guide.md">User guide</a> · <a href="https://github.com/nickalma/laminax/discussions">Discussions</a>
</p>

<p align="center"><img src="docs/images/hero.gif" width="860" alt="A shelf bracket is printed layer by layer, showing walls, skins and infill; then it is loaded with 150 N and coloured by stress; the estimated failure load is 167 N, against 242 N if it is treated as a solid block"></p>

## Why

From the outside a printed part looks solid. Inside it is a few walls, some skins and a lot of air, and it is
weaker between layers than along them. Usual FEA only sees the outside, so it treats the part as a solid block.

LAMINAX reads the G-code your slicer wrote, works out what material is where and which way it runs, and solves
*that* part. Here is the same bracket, with the same mesh, load and PLA data, both ways:

<p align="center"><img src="docs/images/solid_vs_printed.png" width="860" alt="Bracket as a solid block: 242 N failure load, safety factor 1.62, 2.3 mm deflection. As printed, from its G-code: 167 N, 1.11 and 3.7 mm"></p>

For this part, the solid block promises **45 % more load** than the printed one is estimated to take.

## How it works

<p align="center"><img src="docs/images/steps.png" width="100%" alt="Four steps: your STL, its G-code, the material map on the mesh, and the results"></p>

1. **Shape from the STL**, meshed with quadratic tetrahedra.
2. **Material from the G-code**: every bead's position, direction and volume. The slicer's real walls, skins,
   infill density and pattern, not the ones you remember setting.
3. **Infill computed, not guessed**: stiffness and strength of each pattern come from solving its repeating cell.
4. **Solved with [FEniCSx](https://fenicsproject.org/)** as an orthotropic material, and checked for failure
   (Tsai-Wu) separately in walls and skins and in infill.

## What you get

<p align="center"><img src="docs/images/interface.png" width="100%" alt="The LAMINAX interface showing the safety factor of a bracket, with the verdict Below target"></p>

- **A clear verdict**: safety factor, estimated failure load, the critical point, and whether layers separate
  or the infill gives way first.
- **A browser interface** to set supports and loads by picking faces, slice through the results and read values
  at any point. Or the **command line**, with one JSON file per project.
- **A PDF report** with its own checks and warnings, plus a `.vtu` file for ParaView and a CSV.
- **Private by design**: it runs on your computer and uploads nothing.
- **Calibration and infill optimization** scripts (`calibrate.py`, `optimize.py`) for when you have test data
  for your filament or want to save material.

## Install

You need [conda](https://conda-forge.org/download/) (Miniforge recommended) on **macOS** or **Linux**; on
Windows, use WSL2 with Ubuntu. Everything goes into one environment.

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

**In the browser:** run `python laminax.py gui`, open <http://127.0.0.1:8765> and pick an example from
**Open case…**. On macOS you can double-click `LAMINAX.command` instead.

**In the terminal:**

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

The STL and the G-code must be the **same part, sliced as printed**. Scale and rotation between them
are detected automatically. G-code from **Cura** and the **OrcaSlicer** family (Bambu Studio, Orca, Elegoo…) is
tested; PrusaSlicer writes the same format and should work, but is not tested. You do not need a slicer
installed to run analyses.

<details>
<summary><b>More about the interface</b></summary>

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

</details>

<details>
<summary><b>The project file</b></summary>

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

`python laminax.py mesh bracket.laminax.json` only meshes the part and reads its material, without solving:
useful to check the mesh before setting up the load case.

</details>

## How accurate is it?

<p align="center"><img src="docs/images/accuracy.png" width="620" alt="Tensile stiffness, LAMINAX against laboratory measurements: 10 of 13 specimens within 6 %, and three from one study 9 to 19 % low"></p>

**Stiffness can be predicted from the G-code. Strength cannot without data for your filament on your
printer**, because the weak point is the bond between layers and it depends on the printing process.

| Compared with published tests | Result |
|---|---|
| Tensile stiffness vs infill (2 labs, 13 specimens) | within −5 % / +6 % in 10 of 13; −9 % to −19 % in the three of one filament |
| Bending stiffness, 0–100 % infill (15 beams, one laboratory) | within −5 % / +6 % with the filament maker's modulus; the bridged-skin law was fitted on 9 of them and checked on the other 6. A second bending data set does not match ([details](VALIDATION.md#3-bending)) |
| Strength with a literature material | 57 % to 120 % of the measured value, depending on filament and printer |

Until the material is calibrated with a few specimens (`calibrate.py`), treat the safety factor as
indicative. The report and the interface say so too.

**Limits.** The analysis is linear and static: no yielding, creep, fatigue, impact or buckling. Supports
are perfectly rigid. The material library only contains PLA; other filaments need your own material file.

The solver itself is checked against analytical solutions (tension, bending without locking, rotated
orthotropy, thermal strain, a manufactured solution, the Kirsch plate…), and the tests run on Linux and macOS
on every change. See [`VERIFICATION.md`](VERIFICATION.md) and [`VALIDATION.md`](VALIDATION.md).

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

<details>
<summary><b>Repository layout</b></summary>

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

</details>

<details>
<summary><b>Disk use</b></summary>

Everything LAMINAX generates (meshes, the case cache capped at 2 GB, results, compiled kernels) goes to
`.work/` inside the repository, or to `$LAMINAX_WORKDIR`. `python laminax.py clean`
deletes the caches and loose results; `clean --all` also deletes your projects in `.work/projects/`,
including the ones made in the interface.

</details>

## Contributing

**The most useful thing you can send is a broken part.** If you have printed something, loaded it and measured
when it failed or how much it bent, [open a discussion](https://github.com/nickalma/laminax/discussions) with the
STL, the G-code and the numbers, whether LAMINAX got it right or not. Material data for PETG, ABS or ASA is also
very welcome.

For code, start with [`CONTRIBUTING.md`](CONTRIBUTING.md) and the
[open issues](https://github.com/nickalma/laminax/issues). If the project is useful to you, a star helps other
people find it.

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
