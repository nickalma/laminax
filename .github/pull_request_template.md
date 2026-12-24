## What this changes

## How it was checked

- [ ] `python verification/run_all.py T1 T3 T19 T20` passes (and the tests related to the change)
- [ ] New settings are in `settings.py` and `docs/settings.md` is regenerated (`laminax.py settings --write-docs`)
- [ ] `python regression.py` passes, or `examples/reference.json` was regenerated with `python gallery.py` and the change is explained
- [ ] If results change: by how much, and why (analytical solution, published test…)
