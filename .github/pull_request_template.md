## What this changes

## How it was checked

- [ ] `python verificacion/run_all.py T1 T3 T19 T20` passes (and the tests related to the change)
- [ ] New settings are in `ajustes.py` and `docs/settings.md` is regenerated (`laminax.py settings --write-docs`)
- [ ] `python regresion.py` passes, or `examples/reference.json` was regenerated with `python galeria.py` and the change is explained
- [ ] If results change: by how much, and why (analytical solution, published test…)
