# LAMINAX — Validation against published tests

Scripts: `validation/literature.py`, `validation/bending.py` and `validation/bending_porter.py`.

[VERIFICATION.md](VERIFICATION.md) shows that the code solves its equations correctly. This is a
different question: tests from **three independent laboratories** are reproduced, with their geometry
and slicer settings, to see whether the model resembles reality. In tension no parameter was tuned to
make the results fit; the engine changes that came out of this work are bug fixes with an identified
physical cause (§5). In bending there is one fitted law, for skin printed over a gap (bridging, three
parameters): it was fitted on the thin beams of [P19] and checked on the thick ones (§3).

## Summary

| What | Result | Reading |
|---|---|---|
| Stiffness: loss when removing infill (tension, 2 laboratories) | −5 % to +7 % | **Matches** |
| Absolute stiffness with the reference PLA | −5 % to +6 % in 10 of 13 coupons; −9 % to −19 % in the three of Ultimaker PLA | **Matches**, except one filament |
| Strength: loss when removing infill | −22 % to +5 % | Roughly matches, conservative |
| Absolute strength with the reference PLA | 57 % to 120 % of the measured value, depending on the laboratory | **Depends on the filament and printer** |
| Strength ranking between patterns | Grid the strongest (Sarajevo) | Matches by first damage; the three are too close to call by walls and skin alone (§2) |
| Bending stiffness with 0–100 % infill ([P19], 15 beams) | −5 % to +6 % absolute, with the filament maker's modulus | **Matches** once bridged skin is modelled (§3) |
| Bending ([H21]) | the model drops less than the test (+5 to +31 %) | Does not match; the data are doubtful (§3) |

**Conclusion:** stiffness can be predicted from the G-code: within ±6 % of the measured value in 10 of
13 tension coupons, from two laboratories and two printers, and 9 % to 19 % too low in the three
coupons of one filament. Absolute strength cannot: the same model with the same reference PLA gives as
little as 57 % of the measured value in one laboratory and 20 % too much in another. That is the real scatter between
filaments and printers. To give failure loads you need data for the actual material, from a
calibration coupon (`calibrate.py`), or a conservative allowable (§6).

## Sources

| Ref. | Paper | Test | Data used |
|---|---|---|---|
| [P21a] | Pandžić, Hodžić, Kadrić (2021). *TEM Journal* 10(3):1195–1201. [DOI](https://doi.org/10.18421/TEM103-25) | Tension ISO 527-2, Ultimaker S3, Cura 4.8 | Tough PLA, Triangles, 20/60/80/100 % (table 3) |
| [P21b] | Pandžić, Hodžić (2021). *IOP Conf. Ser.: Mater. Sci. Eng.* 1208:012019. [DOI](https://doi.org/10.1088/1757-899X/1208/1/012019) | Same | PLA at 60 %: Triangles, Grid, Cubic (table 2) |
| [H21] | Hodžić, Pandžić (2021). *Proc. 32nd DAAAM Symp.*, 0191–0199. [DOI](https://doi.org/10.2507/32nd.daaam.proceedings.029) | Bending ISO 178, Ultimaker 3, Cura 4.8 | PLA, Triangles/Grid/Gyroid, 20–100 % (labels of figures 13 and 15) |
| [P19] | Porter, Cain, Fox, Harvey (2019). *Virtual and Physical Prototyping* 14(2):148–159. [DOI](https://doi.org/10.1080/17452759.2018.1537064) | Three-point bending, span 101.6 mm, LulzBot Taz 6, Cura LulzBot 2.6 | PolyLite PLA, grid, 0–100 %, beams of 2.55 and 3.825 mm. EI at 20 % and 100 % from the text and table 3; the rest read from figure 7 |
| [G20] | Gonabadi, Yadav, Bull (2020). *Int J Adv Manuf Technol* 111:695–709. [DOI](https://doi.org/10.1007/s00170-020-06138-4) | Tension ASTM D638-IV, 2 mm, with DIC, and Iosipescu shear, Ender-3, Cura 4.0 | PLA, Grid 25/50/75/100 %, patterns at 50 % (tables 5 and 6). Shear strengths (table 7), used in `pla.json` |
| [L24] | Li et al. (2024). *Thin-Walled Structures*. [DOI](https://doi.org/10.1016/j.tws.2024.111800) | Tension ASTM D638 in X, Y and Z | Moduli and tensile strengths of `pla.json` |

[P21a], [P21b] and [H21] are from the University of Sarajevo. [G20] is from Newcastle University.

## How the tests are reproduced

- **Coupons:**
  - [P21] uses the one in figure 8 of [P21b]: 155 mm long, with a narrow section of 80 × 10 × 4 mm.
  - [G20] uses an ASTM D638 type IV at the paper's 2 mm thickness.
  - [H21] uses an 80 × 10 × 4 mm bar on a 64 mm span.
- **Slicing:** with CuraEngine and the profile of the Cura version each paper used, taken from the Cura
  repository:
  - **4.8 (Ultimaker):**
    - 0.15 mm layers;
    - 0.35 mm line, inner wall 0.30 and infill 0.42–0.45 mm;
    - 3-line walls in PLA and 4 in Tough PLA (the 1.23 mm stated in [P21a]);
    - 1.0 or 1.2 mm skins;
    - 95 % skin flow.
  - **4.0 (Ender-3):**
    - 0.4 mm line;
    - 1.2 mm wall, as stated in [G20];
    - 0.6 mm skins and 100 % flow.

  `initial_bottom_layers` is set by hand, because command-line CuraEngine does not recompute it and
  leaves 6 bottom layers (§5).
- **E:** nominal stress over the mean strain across the extensometer gauge (50 mm in ISO, 25 mm in
  ASTM IV).
  - **Rm** is the nominal stress times the part FoS, i.e. the first local failure of a linear analysis,
    whether in the walls and skin or in the infill. The chart and `Rm_pred` in
    `results_literature.json` show the failure of the walls and skin alone, which comes later.
  - **Bending:** the zone under the loading nose is fixed and the load goes on the supports, which is
    the same static problem. Fixing the supports would restrain rotation and make the bar twice as
    stiff.
- **Material:** `materials/pla.json`, the same in every case. Tensile strengths from [L24], shears
  from [G20]; the compressive strengths are an estimate (1.3 × tension), not a measurement.
- **Mesh:** 43,000 to 207,000 quadratic tetrahedra, h = 0.39–0.44 mm.
  - With a mesh 1.5 times coarser, displacement changes by 3.5 % and the FoS by 6.5 %.
  - Equilibrium holds to 0.0 %.

## 1. Tension against infill

![Tension](validation/literature.png)

| Coupon | E measured | E LAMINAX | E/E100 measured → LAMINAX | Rm measured | Rm LAMINAX | Rm/Rm100 measured → LAMINAX |
|---|---|---|---|---|---|---|
| [P21a] 100 % | 2.50 GPa | 2.62 | 1 | 49.5 MPa | 39.4 | 1 |
| [P21a] 80 % | 2.20 | 2.30 | 0.88 → 0.88 (0 %) | 41.6 | 27.4 | 0.84 → 0.69 (−17 %) |
| [P21a] 60 % | 2.10 | 2.13 | 0.84 → 0.81 (−3 %) | 38.9 | 24.3 | 0.79 → 0.62 (−22 %) |
| [P21a] 20 % | 1.90 | 1.89 | 0.76 → 0.72 (−5 %) | 35.4 | 22.3 | 0.72 → 0.57 (−21 %) |
| [G20] 100 % | 2.75 | 2.64 | 1 | 38.0 | 43.6 | 1 |
| [G20] 75 % | 2.50 | 2.36 | 0.91 → 0.90 (−2 %) | 36.0 | 35.4 | 0.95 → 0.81 (−14 %) |
| [G20] 50 % | 2.15 | 2.14 | 0.78 → 0.81 (+3 %) | 30.0 | 35.6 | 0.79 → 0.82 (+4 %) |
| [G20] 25 % | 2.05 | 2.11 | 0.75 → 0.80 (+7 %) | 29.0 | 34.8 | 0.76 → 0.80 (+5 %) |

**Stiffness:** right in both series, even in absolute terms (±5 %), with two filaments, two printers
and two coupons. In [G20] the modulus was measured with DIC, without extensometer uncertainty.

**Strength:** the relative drop with infill is right in Newcastle (−14 % to +5 %) and too large in
Sarajevo (−17 % to −22 %), on the safe side. The absolute value is not right: with the same reference
PLA the model gives 62–80 % of the measured value in Sarajevo and 98–120 % in Newcastle.

The two laboratories do not resemble each other. Newcastle's solid PLA fails at 38 MPa and Sarajevo's
Tough PLA at 49.5. A model with a single material cannot match both; the difference lies in the
filament and the printer.

## 2. Patterns

| Coupon | E measured | E LAMINAX | Rm measured | Rm LAMINAX |
|---|---|---|---|---|
| [P21b] Triangles 60 % | 2.2 GPa | 1.97 | 39.9 MPa | 22.7 |
| [P21b] Grid 60 % | 2.3 | 1.85 | 45.5 | 26.5 |
| [P21b] Cubic 60 % | 2.2 | 2.00 | 39.5 | 24.0 |
| [G20] Gyroid 50 % | 2.20 ± 0.05 | 2.27 | 30 ± 1 | 26.7 |
| [G20] Triangles 50 % | 2.15 ± 0.05 | 2.27 | 31 ± 1 | 28.8 |

- In [G20] both stiffness (+3 % and +6 %) and strength (−11 % and −7 %) are close.
- In [P21b] Grid comes out 6 % less stiff than Triangles and the test gives 5 % more. The test gives E
  to one decimal, so it does not allow more than that.
- By first damage the strength ranking is right: Grid is the strongest (26.5 MPa against 24.0 and
  22.7). By the failure of the walls and skin alone it is not: Grid gives 27.4 MPa and the other two
  about 29, a difference too small to rank them.

## 3. Bending

### 3.1 Stiffness with 0–100 % infill ([P19])

[P19] is the right test for this: it states the skins (2 layers at the bottom and 3 at the top, of
0.2125 mm), sweeps infill from 0 to 100 % and measures the stiffness EI from the slope of the first
0.4 mm of deflection. It does not state the number of walls: 2 are assumed. With that assumption the
mass LAMINAX reads is within 1–3 % of the measured mass for the three beams whose weight the paper
gives.

The earlier model was right at 50 % infill or more and overestimated stiffness below that, the more so
the wider the gap between infill lines: +9 % at 30 %, +17 % at 10 %, +57 % with no infill. The paper's
own beam theory fails the same way. The cause is **bridged skin**: the first layer of the top skin is
laid in the air between infill lines. Its beads are not pressed against anything, stay unbonded to
their neighbours and, in a ±45° skin, the stiffness along the part depends on that bond. This is
supported by the beam being 5–10 % stiffer upside down than right way up, which a symmetric defect
cannot explain.

The reader now detects in the G-code, layer by layer, which skin beads have no material below them
(`material._perdida_por_puentes`), with the half-span *a* of the gap they cross:

- the first bridged layer loses from nothing (*a* ≤ 0.6 mm) to everything (*a* ≥ 1.3 mm);
- each layer above inherits the loss of the one below, multiplied by *a* / 23 mm;
- a single infill line does not save the bead that crosses it; a wall or a solid zone does.

The three numbers were fitted on the thin beams, comparing the stiffness relative to the 100 % beam.
Later, the distribution of layers of different heights was corrected (§5, item 9), which raised the
solid beam by 4 %; the law was not refitted.

The proper comparison is absolute and with that filament's modulus. The maker gives 3283 MPa in
bending for PolyLite PLA, a figure independent of the test. `materials/pla_polylite.json` is
`pla.json` with the moduli scaled so that the solid beam gives that value
(`bending_porter.py --mat materials/pla_polylite.json`; since the analysis is linear, EI scales the
same way).

EI in kN·mm². "Before" is the model without the bridging law, with the same modulus:

| Beam | Infill | Gap | Measured | Before | Now | Error |
|---|---|---|---|---|---|---|
| Thin (fit) | 0 % | 24 mm | 63.0 | 102 | 64.5 | +2 % |
| | 5 % | 20 mm | 78.0 | 103 | 75.5 | −3 % |
| | 10 % | 10 mm | 85.0 | 102 | 81.6 | −4 % |
| | 15 % | 6.7 mm | 87.0 | 103 | 84.5 | −3 % |
| | 20 % | 5 mm | 90.1 | 103 | 85.9 | −5 % |
| | 30 % | 3.3 mm | 91.0 | 102 | 90.7 | 0 % |
| | 50 % | 2 mm | 99.0 | 103 | 99.1 | 0 % |
| | 70 % | 1.4 mm | 102.0 | 106 | 102.6 | +1 % |
| | 100 % | — | 111.9 | 115 | 115.2 | +3 % |
| Thick (check) | 0 % | 24 mm | 157 | 255 | 161 | +3 % |
| | 5 % | 20 mm | 198 | 285 | 206 | +4 % |
| | 10 % | 10 mm | 217 | 290 | 225 | +4 % |
| | 15 % | 6.7 mm | 224 | 289 | 232 | +4 % |
| | 20 % | 5 mm | 226 | 291 | 236 | +4 % |
| | 30 % | 3.3 mm | 238 | 296 | 252 | +6 % |

All 15 beams fall between −5 % and +6 %. The thick beams were not used in the fit and their error
hardly depends on infill (+3 to +6 %); before, it ranged from +24 % to +62 %. With unscaled `pla.json`
they all come out 9–18 % low: that is the material data sheet, not the model. The "Before" column was
computed before the layer-distribution fix; with it, it would rise a few points more.

Limits of this law:
- It is fitted on a single paper, one printer, ±45° skins and 0.21 mm layers.
- It reduces all the stiffness of the layer. With beads aligned with the load, a taut bridge would
  keep part of its longitudinal stiffness and the law would be pessimistic.
- It does not distinguish tension from compression (the real beam is stiffer with the poor skin in
  tension).
- It only corrects stiffness. The strength of bridged skin is not changed.
- Skin resting on print supports does not count as bridged, but it is not reduced for the poor finish
  of that face either.
- In an unsupported overhang the loss is measured from the distance to the support and fades layer by
  layer (capped at 0.6 per layer); there are no overhang tests to back it.

Because the law can drive the result of a part with a lot of bridged skin, the report warns when more
than 10 % of the skin is bridged, and `print.bridge_skin` can be turned off to see the upper bound.

### 3.2 ISO 178 bars ([H21])

![Bending](validation/bending.png)

Here the skin has 7 layers and losing one matters little: the model still drops less than the test as
infill is removed (relative stiffness +5 % to +31 % above the measured value; before, up to +33 %).

The data do not allow going further. [H21] does not state the skins, walls or print orientation (only
"Normal 0.15 mm profile"), and gives a bending modulus of 5.54 GPa for solid PLA, which is impossible
(moulded PLA is around 3.5 GPa). Its curves (figure 8) also show that the bar yields well before the
maximum and does not break: its "flexural strength" is a yield load, which a linear first-failure
analysis cannot give. In absolute terms the model's is 65–92 % of the measured value.

## 4. What this allows you to say

- **Stiffness:** "LAMINAX predicts the stiffness of printed PLA parts from the G-code within ±6 %
  in 10 of 13 published tension coupons, from two laboratories (Sarajevo, Newcastle) and two printers;
  in the other three, all of one filament, it is 9 % to 19 % too low." In bending, the stiffness of the 15 beams of [P19] falls between −5 % and +6 % with the
  maker's modulus.
- **Strength:** "The strength prediction depends on the material data. With literature data, 57 % to
  120 % of the measured value; with a calibrated material, pending your own tests."
- **What cannot be said:** "validated" without qualification, or any accuracy figure for strength.

## 5. Engine bugs found and fixed

Each has a confirmed physical cause, and its fix does not depend on any test's data.

1. **Alternating skins read as 0°.** The reader averaged the bead direction over ~1 mm cells. With
   beads at +45 and −45 layer by layer, the double-angle average cancels and gave 0°: all the skin along
   X, its strongest direction. Walls and skin are now a two-ply laminate: the stiffness is the mean of
   both plies and failure is checked in each. Covered by T15.
2. **Part upside down and shifted in height.** The STL/G-code aligner fits the STL surface to the bead
   axes. The first layer sits at 0.2 mm although the material starts at the bed, and for symmetric parts
   it chose any orientation, even flipped. In a 4 mm bar the bottom layer came out with 76 % or 97 %
   material depending on the slicing, and bending stiffness did not grow with infill. The part now
   rests on the bed and, among equivalent orientations, the STL's own is kept.
3. **`slice_part.py`: 6 bottom layers instead of 4.** `initial_bottom_layers` is a computed setting that
   command-line CuraEngine leaves at its default. It affected every G-code sliced with
   `slice_part.py` (validation and tests).
4. **Estimated shear strengths.** `pla.json` had S_XY = 28 MPa and S_XZ, S_YZ = 21–23 MPa, estimated as
   fractions of X_T. They are now the Iosipescu values of [G20]: 35 MPa in the layer plane and 18 MPa
   between layers.
5. **Solid reference.** The material data come from coupons printed at 100 %. What the reader sees in
   the solid zones of each G-code is now taken as that material, instead of discounting porosity twice.
6. **Infill density in thin cores.** The infill phase was measured with the three-layer window of the
   skin, and the skin spilled into the neighbouring infill layers. It is now measured layer by layer in
   Z.
7. **Bridged skin.** The reader counted all skin as sound. The first layer over sparse infill is printed
   in the air and carries almost nothing (§3.1). Covered by T18.
8. **Undeclared filament diameter.** Cura does not write it in the G-code and the reader assumed
   1.75 mm: with 2.85 mm filament it read 38 % of the material without warning. It now infers it from
   how full the skin comes out and, if it cannot, warns. `slice_part.py` writes it into the G-codes it
   produces. Covered by T18.
9. **Layers of different heights.** The reader put each whole layer into one slice of the grid with the
   mean height. With adaptive layers (0.10–0.30 mm) or a taller first layer, some slices overflowed and
   others stayed empty: a solid sphere read with bands at 80 %. Each layer is now spread over the slices
   it occupies according to its real height. Covered by T13.
10. **Memory.** Test T7 meshed finely around the whole plate and its factorisation exceeded 10 GB. In
    hollow parts (plastic next to voids a million times softer) the multigrid failed and the fallback
    (BoomerAMG) went past 8 GB without converging: the engine now first retries GAMG with an SOR
    smoother, which converges in 2.7 GB.

**Still open:** Cura's 100 % infill (zigzag at 95 % flow and no overlap with the walls) is read at 90 %
and handled with the infill law at that density. That law is interpolated between the computed 70 %
and solid, so between 70 % and 100 % the accuracy is lower.

## 6. What is still needed to give failure loads

1. **Calibrate each user's material.** 3–5 tensile coupons of your filament on your printer are enough
   to set X_T and the interlayer strength (`calibrate.py`). This is what is done with any engineering
   material.
2. **Meanwhile, a conservative allowable.** With literature data the model gives up to 20 % too much
   (Newcastle). A factor of 0.8 on the strengths in `pla.json` would put every case on the safe side.
   That is a design decision still to be taken, not a fit.
3. **Non-linear failure.** The FoS is the first local failure of a linear analysis. The real coupon
   yields before it breaks (PLA at 2–6 % strain), which explains part of why the model falls short in
   Sarajevo and in bending.
4. **Bending:** stiffness matches [P19]. Flexural strength needs item 3 and a test of its own.

## Limits

- Stiffness and strength are measured on coupons in tension and bending. There are no tests of real
  parts with stress concentrations.
- [P21] and [H21] give no standard deviations and do not say how they measured E. [G20] does
  (±0.05 GPa, DIC).
- The strengths of [H21] are read from the labels of its figures.
- Discarded:
  - Sanchaniya et al. (2025): no solid reference coupon and the wall is poorly defined.
  - Pandžić et al. (2019): Rm only, no solid coupon, and not monotonic with density.
  - Liber-Kneć et al. (2025): uses a pattern LAMINAX does not compute.

## Reproduce

```bash
python validation/literature.py       # 13 tension cases, about 8 min
python validation/bending.py          # 13 bending cases, about 5 min
python validation/bending_porter.py   # 15 beams of [P19], about 14 min
python validation/bending_porter.py --mat materials/pla_polylite.json   # the table in §3.1
```
