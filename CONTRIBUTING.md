# Contributing to LAMINAX

Thanks for helping. Bug reports with a part that breaks LAMINAX are the most valuable contribution of all.

## Reporting a bug

Open an issue with the **bug report** template. Please attach, if you can share them:

- the STL and the G-code (or a smaller part that shows the same problem),
- your `*.laminax.json` project file,
- the full console output of `python laminax.py run …`,
- `python laminax.py --version`, your OS, and the slicer and version that wrote the G-code.

If the part is confidential, a simplified shape that still fails is just as useful.

## Development setup

```bash
conda env create -f environment.yml
conda activate laminax
python verification/run_all.py T1 T3 T19 T20      # quick check, ~2 min
```

`python verification/run_all.py` with no arguments runs the whole bench (over half an hour). CI runs the
subset in `.github/workflows/tests.yml` on Linux and macOS for every pull request.

## Ground rules for changes

- **Physics changes need evidence.** A change to the solver, the material map or the infill laws must keep
  the verification bench green and, if it changes results, say by how much and why, ideally against an
  analytical solution or a published test (see [VALIDATION.md](VALIDATION.md)). `python regression.py`
  checks the examples against `examples/reference.json`; if your change moves them on purpose, run
  `python gallery.py` to update the reference and the table in `examples/README.md`, and explain the change
  in the pull request.
- **Every new setting goes in `settings.py`** with its type, unit, default, range, level and help text; then
  run `python laminax.py settings --write-docs`. Never read settings from environment variables or
  hard-code them.
- **Errors are for users**: a clear message saying what is wrong and how to fix it, never a traceback.
- **No test depends on files that are not in the repository.** Generate the geometry and G-code inside the
  test (see `verification/test_material.py::_gcode_bloque`).
- Everything the program writes goes through `paths.py` (the work folder), never next to the code.
- Language: the code, comments and commit messages may be in Spanish or English; anything a user sees
  (interface, messages, settings, docs) is in English.

## Pull requests

Keep them focused on one change, describe what it fixes and how you checked it, and add a test. By
contributing you agree that your contribution is licensed under the project's MIT license.
