"""Check local infill sensitivities on the T9 cantilever. Run on one MPI rank.

Compliance measures stiffness under a given load. A stiffer layout can still
have a lower safety factor. Only the infill stiffness varies on this fixed slice.
"""
import argparse
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import paths  # set JIT location before importing DOLFINx
import ufl
from dolfinx import fem
from dolfinx.fem.petsc import LinearProblem
from mpi4py import MPI

import infill
from test_failure import _stl_caja
from test_material import B9, H9, L9, _config_viga, _gcode_bloque

STEP = 0.001  # at most 0.1 percentage point of local infill


def beam(folder, nominal, edge):
    stl, gcode = str(folder / "beam.stl"), str(folder / "beam.gcode")
    _stl_caja(stl, L9, B9, H9)
    _gcode_bloque(gcode, L9, B9, H9, nominal)
    config = _config_viga(gcode, stl)
    config["mesh"]["surface_edge_mm"] = edge
    config["advanced"] = {"preconditioner": "lu"}
    for kind, suffix in (("report", "json"), ("xdmf", "xdmf"), ("pdf", "pdf")):
        config["files"]["output_" + kind] = str(folder / ("baseline." + suffix))
    case = folder / "case.json"
    case.write_text(json.dumps(config))
    subprocess.run([sys.executable, "prepare_part.py", "--config", str(case)], cwd=ROOT, check=True)

    # solve.py is a script. Run it in process to reuse its forms and quadratic
    # displacement directly, before any projection for visualisation.
    argv = ["solve.py", "--config", str(case), "--mat", str(ROOT / "materials/pla.json")]
    with patch.object(sys, "argv", argv):
        return SimpleNamespace(**runpy.run_path(str(ROOT / "solve.py")))


def sensitivity(s, fields):
    """Differentiate the four stiffness factors on each smooth log-log segment."""
    rho = s._rho  # local density within the core, which varies even at fixed nominal infill
    knots = [row["rho"] for row in infill._tabla(s.celda_relleno)]
    knots = np.array([*knots, np.clip(s.rho_macizo, knots[-1] + 0.05, 1.0)])
    factors = infill.factores(s.celda_relleno, knots, s.rho_macizo)
    segment = np.clip(np.searchsorted(knots, rho) - 1, 0, len(knots) - 2)
    # Both probes must stay inside the same interval. Skip solid and saturated cells.
    active = (s._phi_c > 1e-6) & (rho - STEP > knots[segment]) & (rho + STEP < knots[segment + 1])

    # For K u = f and fixed f, d(f.T u) = -u.T dK u. Hold u fixed in this derivative.
    energy = ufl.action(ufl.action(s.a, s.uh_mec), s.uh_mec)
    test = ufl.TestFunction(s.W_escalar)
    terms = []
    for key, field in fields.items():
        # On this segment factor = a*rho**p, so factor' = p*factor/rho.
        exponent = np.diff(np.log(factors[key])) / np.diff(np.log(knots))
        slope = fem.Function(s.W_escalar)
        slope.x.array[active] = exponent[segment[active]] * field.x.array[active] / rho[active]
        terms.append(ufl.derivative(energy, field, slope * test))
    gradient = -fem.assemble_vector(fem.form(sum(terms))).array.copy()
    mass_slope = s._phi_c * s.vol_cell.x.array * s.material_properties["density_g_cm3"] / 1000
    return gradient, mass_slope, active


def verify(s):
    fields = {"E_xy": s.f_xy, "E_z": s.f_z, "G_z": s.f_sh, "G_xy": s.f_sxy}
    gradient, mass_slope, active = sensitivity(s, fields)
    print(f"Eligible cells: {active.sum()} of {len(active)}")

    # Independently integrate the whole part before and after each density change.
    probe = fem.Function(s.W_escalar)
    volume = fem.form((s.vf_solido + (1 - s.vf_solido) * probe) * ufl.dx)

    def mass_g(delta):
        probe.x.array[:] = s._rho + delta
        return fem.assemble_scalar(volume) * 1e-3 * s.material_properties["density_g_cm3"]

    # Reassemble K at each perturbation, keeping loads, supports and toolpaths fixed.
    problem = LinearProblem(s.a, s.L_mecanico, bcs=s.bcs, petsc_options_prefix="infill_check_",
                            petsc_options={"ksp_type": "preonly", "pc_type": "lu",
                                           "ksp_error_if_not_converged": True})
    load = fem.form(ufl.action(s.L_mecanico, problem.u))

    def compliance(delta):
        updated = infill.factores(s.celda_relleno, s._rho + delta, s.rho_macizo)
        for key, field in fields.items():
            field.x.array[:] = np.maximum(updated[key], 1e-9)
        problem.solve()
        return fem.assemble_scalar(load)

    def check(label, direction):
        predicted = gradient @ direction
        plus, minus = compliance(STEP * direction), compliance(-STEP * direction)
        centred = (plus - minus) / (2 * STEP)
        error = abs(predicted - centred) / max(abs(centred), 1e-12)
        print(f"{label}: predicted {predicted:.7g}, centred {centred:.7g} N mm, relative error {error:.3g}")
        if not (error < 1e-3 and predicted < 0):
            raise AssertionError(f"Incorrect derivative for {label}")
        return plus, minus

    baseline = fem.assemble_scalar(fem.form(ufl.action(s.L_mecanico, s.uh_mec)))
    np.testing.assert_allclose(compliance(0), baseline, rtol=1e-8, atol=0)
    initial_mass = mass_g(0)
    x = s.W_escalar.tabulate_dof_coordinates()[:, 0]
    ends = s.domain.geometry.x[:, 0]
    third = np.floor(3 * (x - ends.min()) / np.ptp(ends))
    gains, per_gram = {}, {}
    for i, name in enumerate(("root", "middle", "tip")):
        region = (active & (third == i)).astype(float)
        grams = mass_slope @ region
        if grams <= 0:
            raise AssertionError(f"No eligible infill in the {name} region")
        np.testing.assert_allclose(mass_g(STEP * region) - initial_mass, STEP * grams, rtol=1e-8)
        check(name, region)
        per_gram[name] = region / grams
        gains[name] = -gradient @ per_gram[name]
        print(f"  Compliance reduction per gram: {gains[name]:.4f} N mm/g")

    donor, receiver = min(gains, key=gains.get), max(gains, key=gains.get)
    direction = per_gram[receiver] - per_gram[donor]
    direction /= np.max(np.abs(direction))
    delta = STEP * direction
    moved = mass_g(np.maximum(delta, 0)) - initial_mass
    if not (moved > 0 and abs(mass_g(delta) - initial_mass) < 1e-12):
        raise AssertionError("Expected a mass-neutral transfer")
    plus, minus = check("transfer", direction)
    if not plus < baseline < minus:
        raise AssertionError("Expected lower compliance and the opposite effect on reversal")
    print(f"PASS: {donor} to {receiver}, {1000 * moved:.4f} mg, "
          f"compliance down {100 * (baseline - plus) / baseline:.6f}%")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edge-mm", type=float, default=2.5, choices=(2.0, 2.5))
    args = parser.parse_args()
    if MPI.COMM_WORLD.size != 1:
        parser.error("Run this example on a single MPI rank")
    for nominal in (0.15, 0.30):
        print(f"\nT9 cantilever, {nominal:.0%} nominal infill, {args.edge_mm} mm mesh target")
        with tempfile.TemporaryDirectory(dir=paths.TRABAJO) as tmp:
            verify(beam(Path(tmp), nominal, args.edge_mm))
