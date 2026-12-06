# Assumptions behind the Ultra Light / half-cell change and its test suite

Written so a reviewer can check them independently. Status: **unverified** unless stated.

## Scope decisions (user-approved)
- Plugin builds STL in JS (`gridfinity_bin.html`, mesh built without CSG); `gridfinity_bin.scad` is only a mirror. OpenSCAD is not a plugin dependency.
- "Ultra Light" = preset (wall 1.0 mm, floor 1.0 mm, scoop off) + **hollow base** + optional half cells (+0.5 on right/back). No ribbed label.
- Hollow base (added after the first review found Ultra Light saved only ~10 %): a hollow cell is a 1.0 mm floor plate plus a ~1 mm shell following the foot profile, open upward into the compartment (measured on the reference design's rendered output; no code copied). Built as closed solids, no CSG. A cell is hollow only if its pocket lies inside ONE compartment (so no divider hangs over the void) and clear of that compartment's scoop reach (+0.5 mm); never with magnets/screws (solid feet keep their holes). Floor plate = max(floor, 0.8 mm).
- Ultra checkbox: remembers and restores the previous wall/floor/scoop on untick.
- No code copied from HuMa_Meng's Ultra Light scad (CC BY-NC-SA 4.0, not MIT compatible). Ideas only, credited in README. The repo has no LICENSE file; the user stated it is MIT.

## Geometry assumptions
1. Half cell = 21 mm cell with a Gridfinity foot scaled to 20.5 mm top (GAP 0.5), same chamfers and corner radii. Not in the official spec text I could verify; the scad Ultra Light file was not checked for how it shapes half feet.
2. No magnet/screw holes in half cells (26 mm hole pattern does not fit 21 mm).
3. Half cells sit on +X / +Y only, whole bin stays centred on the origin.
4. Compartment/divider maths in `derive()` works unchanged for fractional footprints (uses OX/OY only).
5. Slab, walls and lip use the full OX x OY outline, so they need no change.

## Test-suite assumptions
6. The plugin mesh is a set of closed solids with coincident back-to-back faces; therefore signed volume, signed section area and winding number are valid on the raw mesh, and an oriented directed-edge balance check equals "watertight".
7. Overhang rule: faces steeper than 45 deg from vertical need support; flat roofs are acceptable if the largest unsupported disc is < 7 mm (magnet pocket 6.5 mm is the design maximum). Outer-skin samples within 0.05 mm of the bbox are skipped (ray test unreliable on the skin).
8. Comparison tolerances: bbox 0.03 mm, volume 1.2 %, section area 3 %, occupancy IoU > 0.985, all derived from observation, not from a spec.
9. Scoop zone (floor .. floor+1.2 mm) allowed up to 12 % section-area deviation: measured ~9.5 %, cause is a different ramp profile in JS vs scad. Not investigated which one is "right".
10. Wall < 1.1 mm: JS starts the lip 45 deg support 0.1 mm below body top; scad hides it under its compartment cut. Reviewer found the scad cut also trims the top 0.1 mm of dividers and label tabs (<= 0.4 % volume). Judged harmless; window z in [body-0.2, body] excluded from the comparison.
11. Minimum wall 0.8 mm (2 perimeters at 0.4 mm) assumed OK for Ultra Light; not checked against slicer behaviour.
12. Material: Ultra preset alone saves ~10 %; with the hollow base a 2x1x6 bin is ~50 % lighter (reference design: ~50 %). Thresholds in the tests are set just beyond the measured values.
13. Hollow base mismatch risk: JS and scad implement the same rule independently; compared by the OpenSCAD tests (volume 1.2 %, sections 3 %, occupancy).
14. Fillet band (0.8 mm, 45 deg) over a hollow pocket leaves a 0.8 mm bridge at the cavity edge. Accepted as printable.

## Known gaps
- Hollow base is skipped for cells that a divider crosses, that sit under a finger scoop, or that carry magnets/screws; those stay solid. Layouts whose compartments do not line up with the 42 mm grid therefore get little or no saving.
- With screws the floor is forced to >= 2.05 mm.
- Editing wall/floor by hand while Ultra Light is ticked leaves the box ticked (filename suffix stays).
- Never opened in OrcaSlicer; UI behaviour (checkbox handlers, saved settings, preview) only checked by static regex and a headless geometry run.
- Plate mode ignores halfX/halfY by construction, not by test.
- The checks compare JS against the scad that was edited in the same change (half-cell loops), so shared mistakes would not show.
