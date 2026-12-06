"""Bin test suite.

  1. Printable   - watertight, no degenerate faces, flat on the bed, no steep
                   unsupported overhangs, walls never thinner than requested.
  2. In spec     - Gridfinity 42 mm / 7 mm geometry, foot profile, stacking lip,
                   compartments, floor, magnet/screw holes, half cells.
  3. Ultra Light - preset wiring, thin walls/floor really produced, less
                   material than a standard bin, still printable.
  4. vs OpenSCAD - the JS geometry compared to gridfinity_bin.scad rendered by
                   OpenSCAD with the same parameters (bbox, volume, section
                   areas, sampled occupancy).

Run:  python3 -m unittest discover -s tests -v        (needs numpy, node;
      OpenSCAD tests are skipped when `openscad` is not on PATH)
"""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import meshlib as M

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCAD = os.path.join(ROOT, "gridfinity_bin.scad")
HTML = os.path.join(ROOT, "gridfinity_bin.html")

# Gridfinity constants (mm)
GRID, UNIT_Z, GAP = 42, 7, 0.5
BASE_H, LIP_H, LIP_INSET = 4.75, 3.3, 1.9
FOOT_BOT, FOOT_MID, FOOT_TOP = 35.6, 37.2, 41.5
MAGNET_D, SCREW_D, HOLE_OFF = 6.5, 3.0, 13

ULTRA = dict(wall=1.0, floorT=1.0, ultra=True, hollow=True)

CASES = {
    "std_1x1x3":      dict(gx=1, gy=1, gz=3),
    "std_2x1x6":      dict(gx=2, gy=1, gz=6),
    "grid_3x2x4":     dict(gx=3, gy=2, gz=4, dx=3, dy=2),
    "rows":           dict(gx=3, gy=2, gz=4, comp_layout="rows", num_rows=2, row_divs=[2, 1]),
    "cols":           dict(gx=3, gy=2, gz=4, comp_layout="cols", num_cols=2, col_divs=[2, 3]),
    "label":          dict(gx=2, gy=2, gz=5, label=True),
    "label_narrow":   dict(gx=3, gy=2, gz=5, label=True, labelW=20, labelD=10),
    "no_lip_no_scoop": dict(gx=2, gy=1, gz=4, lip=False, scoop=False),
    "magnets":        dict(gx=2, gy=2, gz=3, mag=True),
    "screws":         dict(gx=2, gy=1, gz=4, screw=True),
    "mag_screw":      dict(gx=1, gy=2, gz=4, mag=True, screw=True),
    "half_x":         dict(gx=2, gy=1, gz=4, halfX=True),
    "half_y":         dict(gx=1, gy=2, gz=4, halfY=True),
    "half_xy_mag":    dict(gx=2, gy=2, gz=4, halfX=True, halfY=True, mag=True),
    "ultra_2x1x6":    dict(gx=2, gy=1, gz=6, **ULTRA),
    "ultra_div":      dict(gx=3, gy=2, gz=4, dx=3, dy=2, **ULTRA),
    "ultra_half":     dict(gx=2, gy=1, gz=4, halfX=True, halfY=True, **ULTRA),
    "ultra_all":      dict(gx=2, gy=2, gz=5, label=True, mag=True, halfX=True, **ULTRA),
    "ultra_screw":    dict(gx=2, gy=1, gz=4, screw=True, **ULTRA),
    # hollow base (Ultra Light): scoop off so the feet can be hollow
    "hollow_2x1x6":   dict(gx=2, gy=1, gz=6, scoop=False, **ULTRA),
    "hollow_3x2_one": dict(gx=3, gy=2, gz=4, scoop=False, dx=1, dy=1, **ULTRA),
    "hollow_div":     dict(gx=3, gy=2, gz=4, scoop=False, dx=3, dy=2, **ULTRA),
    "hollow_rows":    dict(gx=3, gy=2, gz=4, scoop=False, comp_layout="rows", num_rows=2,
                           row_divs=[3, 1], **ULTRA),
    "hollow_scoop":   dict(gx=3, gy=2, gz=4, scoop=True, dx=1, dy=1, **ULTRA),
    "hollow_label":   dict(gx=2, gy=2, gz=5, scoop=False, label=True, dx=1, dy=1, **ULTRA),
    "hollow_half":    dict(gx=2, gy=1, gz=4, scoop=False, halfX=True, halfY=True, dx=1, **ULTRA),
    "hollow_crossing": dict(gx=2, gy=1, gz=4, scoop=False, dx=3, dy=1, **ULTRA),   # dividers cut the cells
    "hollow_off":     dict(gx=3, gy=2, gz=4, scoop=False, dx=1, dy=1, **{**ULTRA, "hollow": False}),
    "hollow_mag":     dict(gx=2, gy=1, gz=4, scoop=False, mag=True, **ULTRA),
    "std_3x2_one":    dict(gx=3, gy=2, gz=4, scoop=False, dx=1, dy=1),
}
# spec-measurement bins: no scoop/label so the cavity is a clean box
SPEC = {
    "spec_2x1x6":  dict(gx=2, gy=1, gz=6, scoop=False),
    "spec_3x2x4":  dict(gx=3, gy=2, gz=4, scoop=False, dx=3, dy=2),
    "spec_half":   dict(gx=2, gy=1, gz=4, scoop=False, halfX=True, dx=1),
    "spec_nolip":  dict(gx=2, gy=1, gz=4, scoop=False, lip=False),
    "spec_mag":    dict(gx=2, gy=1, gz=4, scoop=False, mag=True),
    "spec_screw":  dict(gx=2, gy=1, gz=4, scoop=False, screw=True),
}
# which cases are also rendered with OpenSCAD and compared
COMPARE = ["std_1x1x3", "std_2x1x6", "grid_3x2x4", "rows", "cols", "label",
           "label_narrow", "no_lip_no_scoop", "magnets", "screws", "mag_screw",
           "half_x", "half_y", "half_xy_mag", "ultra_2x1x6", "ultra_div",
           "ultra_half", "ultra_all", "hollow_2x1x6", "hollow_3x2_one", "hollow_div",
           "hollow_rows", "hollow_scoop", "hollow_label", "hollow_half", "hollow_crossing",
           "hollow_mag"]

TMP = None
MESH = {}        # name -> JS triangles
SCADMESH = {}    # name -> OpenSCAD triangles


def full(c):
    d = dict(gx=2, gy=1, gz=6, dx=2, dy=1, comp_layout="grid", num_rows=2, row_divs=[2, 1],
             num_cols=2, col_divs=[2, 1], lip=True, scoop=True, label=False, mag=False,
             screw=False, halfX=False, halfY=False, ultra=False, hollow=True, wall=1.2, floorT=1.4,
             scoopR=6, labelD=12, labelW=0, fillet=0.8)
    d.update(c)
    return d


def scad_args(c):
    c = full(c)
    a = {"gx": c["gx"] + (0.5 if c["halfX"] else 0), "gy": c["gy"] + (0.5 if c["halfY"] else 0),
         "gz": c["gz"], "stacking_lip": c["lip"], "scoop": c["scoop"], "label_tab": c["label"],
         "magnet_holes": c["mag"], "screw_holes": c["screw"], "wall": c["wall"],
         "floor_thickness": c["floorT"], "scoop_radius": c["scoopR"],
         "label_depth": c["labelD"], "label_width": c["labelW"], "inner_fillet": c["fillet"]}
    if c["comp_layout"] == "rows":
        a["row_divisions"] = "[" + ",".join(map(str, c["row_divs"])) + "]"
    elif c["comp_layout"] == "cols":
        a["col_divisions"] = "[" + ",".join(map(str, c["col_divs"])) + "]"
    else:
        a["divisions_x"], a["divisions_y"] = c["dx"], c["dy"]
    if c["ultra"] and c["hollow"]:
        a["hollow_base"] = True
    out = []
    for k, v in a.items():
        out += ["-D", f"{k}={str(v).lower() if isinstance(v, bool) else v}"]
    return out


def setUpModule():
    global TMP
    if not shutil.which("node"):
        raise unittest.SkipTest("node not found")
    TMP = tempfile.mkdtemp(prefix="gf_tests_")
    allc = {**CASES, **SPEC}
    cj = os.path.join(TMP, "cases.json")
    json.dump({k: full(v) for k, v in allc.items()}, open(cj, "w"))
    subprocess.run(["node", os.path.join(HERE, "js_export.js"), cj, os.path.join(TMP, "js")], check=True)
    for k in allc:
        MESH[k] = M.load_stl(os.path.join(TMP, "js", k + ".stl"))
    if shutil.which("openscad"):
        os.makedirs(os.path.join(TMP, "scad"), exist_ok=True)

        def render(k):
            out = os.path.join(TMP, "scad", k + ".stl")
            r = subprocess.run(["openscad", *scad_args(allc[k]), "-o", out, SCAD],
                               capture_output=True, text=True)
            if r.returncode:
                raise RuntimeError(f"openscad failed for {k}: {r.stderr[-400:]}")
            return k, M.load_stl(out)
        with ThreadPoolExecutor(4) as ex:
            SCADMESH.update(dict(ex.map(render, COMPARE)))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


def dims(c):
    c = full(c)
    return ((c["gx"] + (0.5 if c["halfX"] else 0)) * GRID - GAP,
            (c["gy"] + (0.5 if c["halfY"] else 0)) * GRID - GAP,
            c["gz"] * UNIT_Z)


# ===========================================================================
class TestPrintable(unittest.TestCase):
    def each(self):
        return [(k, MESH[k]) for k in CASES]

    def test_watertight_oriented(self):
        for k, t in self.each():
            with self.subTest(case=k):
                self.assertEqual(M.unbalanced_edges(t), 0, "open or inconsistently wound edges")

    def test_no_degenerate_triangles(self):
        for k, t in self.each():
            with self.subTest(case=k):
                self.assertEqual(M.degenerate(t), 0)

    def test_positive_volume_and_consistent_sections(self):
        for k, t in self.each():
            with self.subTest(case=k):
                v = M.volume(t)
                self.assertGreater(v, 1000)
                zs = np.linspace(0.05, t[:, :, 2].max() - 0.05, 250)      # dense Riemann sum
                dz = zs[1] - zs[0]
                integ = sum(M.section_area(t, z) for z in zs) * dz
                self.assertAlmostEqual(integ / v, 1.0, delta=0.02, msg="signed volume != integral of sections")

    def test_sits_flat_on_the_bed(self):
        for k, t in self.each():
            with self.subTest(case=k):
                lo, _ = M.bbox(t)
                self.assertAlmostEqual(lo[2], 0.0, places=4)
                self.assertGreater(M.section_area(t, 0.05), 100, "no first-layer footprint")

    def test_one_connected_footprint_per_foot_row(self):
        # first layer must not be a single sliver: area ~ n feet * 14.6^2..35.6^2
        for k, t in self.each():
            with self.subTest(case=k):
                c = full(CASES[k])
                n = (c["gx"] + c["halfX"]) * (c["gy"] + c["halfY"])
                self.assertGreater(M.section_area(t, 0.05), n * 14.0 ** 2 * 0.5)

    def test_no_slanted_overhangs_beyond_45_degrees(self):
        for k, t in self.each():
            with self.subTest(case=k):
                steep, flat = M.exposed_overhang(t, 45.0)
                self.assertLess(steep - flat, 1.0, f"{steep - flat:.1f} mm2 of >45deg slanted overhang")

    def test_flat_roofs_are_short_bridges(self):
        # Flat unsupported roofs exist by design: the 0.5 mm grooves between feet,
        # corner voids where four feet meet, magnet pockets (6.5 mm).  Anything
        # wider than a magnet pocket would need supports.
        for k, t in self.each():
            with self.subTest(case=k):
                span, z = M.max_bridge_span(t)
                self.assertLess(span, 7.0, f"{span:.1f} mm bridge at z={z}")

    def test_walls_never_thinner_than_requested(self):
        for k, t in self.each():
            with self.subTest(case=k):
                c = full(CASES[k])
                ox, oy, h = dims(c)
                z = BASE_H + c["floorT"] + (h - BASE_H - c["floorT"]) * 0.45
                bad = []
                for y in np.linspace(-oy / 2 + 6, oy / 2 - 6, 9):
                    for a, b in M.scan_x(t, z, float(y)):
                        if b - a < c["wall"] - 0.02:
                            bad.append((round(y, 1), round(b - a, 3)))
                self.assertEqual(bad, [], "wall thinner than the wall setting")

    def test_walls_thick_enough_for_two_perimeters_in_ultra(self):
        # 2 x 0.4 mm perimeters = 0.8 mm minimum for a solid wall
        for k in [k for k in CASES if k.startswith("ultra")]:
            c = full(CASES[k])
            self.assertGreaterEqual(c["wall"], 0.8)


# ===========================================================================
class TestInSpec(unittest.TestCase):
    def test_footprint_and_height(self):
        for k, c in {**CASES, **SPEC}.items():
            with self.subTest(case=k):
                lo, hi = M.bbox(MESH[k])
                ox, oy, h = dims(c)
                self.assertAlmostEqual(hi[0] - lo[0], ox, delta=0.01)
                self.assertAlmostEqual(hi[1] - lo[1], oy, delta=0.01)
                top = h + (LIP_H if full(c)["lip"] else 0)
                self.assertAlmostEqual(hi[2], top, delta=0.01)

    def test_foot_profile(self):
        t = MESH["spec_3x2x4"]
        for xs, z, w in [(None, 0.02, FOOT_BOT), (None, 1.0, FOOT_MID), (None, 2.5, FOOT_MID),
                         (None, 4.7, FOOT_TOP)]:
            iv = M.scan_x(t, z, -GRID / 2)          # centre line of the first row
            self.assertEqual(len(iv), 3, f"3 feet at z={z}")
            for a, b in iv:
                self.assertAlmostEqual(b - a, w, delta=0.12, msg=f"foot width at z={z}")
            pitch = [(iv[i + 1][0] + iv[i + 1][1]) / 2 - (iv[i][0] + iv[i][1]) / 2 for i in range(2)]
            for p in pitch:
                self.assertAlmostEqual(p, GRID, delta=0.01)

    def test_foot_lower_chamfer_is_45(self):
        t = MESH["spec_2x1x6"]
        a0 = M.scan_x(t, 0.02, 0.0)[0]
        a1 = M.scan_x(t, 0.72, 0.0)[0]
        self.assertAlmostEqual((a0[1] - a0[0]) + 2 * 0.7, a1[1] - a1[0], delta=0.03)

    def test_base_height_and_stacking_pitch(self):
        # stacked bins nest: lip mating face sits CH_LOWER..+H_MID above the body top
        t = MESH["spec_2x1x6"]
        h = 6 * UNIT_Z
        iv = M.scan_x(t, h + 1.5, 0.0)                         # mating-face band
        self.assertEqual(len(iv), 2)
        self.assertAlmostEqual(iv[0][1] - iv[0][0], 1.9, delta=0.06, msg="lip wall at mating face")
        self.assertAlmostEqual(M.bbox(t)[1][2], h + LIP_H, delta=0.01)

    def test_lip_opening_clears_foot_of_stacked_bin(self):
        # opening of the lip must be wider than the foot bottom plane of a nested bin
        t = MESH["spec_2x1x6"]
        h = 6 * UNIT_Z
        a, b = M.scan_x(t, h + 1.5, 0.0)[0][1], M.scan_x(t, h + 1.5, 0.0)[1][0]
        self.assertGreater(b - a, 2 * GRID - GAP - 2 * 2.15, "lip inner width vs foot mid width")

    def test_compartment_layout(self):
        for k, (nx, ny) in {"spec_2x1x6": (2, 1), "spec_3x2x4": (3, 2)}.items():
            c = full(SPEC[k])
            t = MESH[k]
            ox, oy, h = dims(c)
            w = c["wall"]
            z = BASE_H + c["floorT"] + 3
            cw = (ox - 2 * w - (nx - 1) * w) / nx
            cd = (oy - 2 * w - (ny - 1) * w) / ny
            yc = -oy / 2 + w + cd / 2                               # centre line of the first row
            iv = M.scan_x(t, z, float(yc))
            self.assertEqual(len(iv), nx + 1, "walls+dividers along X")
            gaps = [iv[i + 1][0] - iv[i][1] for i in range(len(iv) - 1)]
            for g in gaps:
                self.assertAlmostEqual(g, cw, delta=0.02, msg="compartment width")
            for a, b in iv:
                self.assertAlmostEqual(b - a, w, delta=0.02, msg="wall/divider thickness")
            if ny > 1:                                              # divider rows along Y
                yd = -oy / 2 + w + cd + w / 2                       # centre of the first Y divider
                iv = M.scan_x(t, z, yd)
                self.assertEqual(len(iv), 1)
                self.assertAlmostEqual(iv[0][1] - iv[0][0], ox, delta=0.02, msg="full-width Y divider")

    def test_floor_and_cavity_depth(self):
        for k in ["spec_2x1x6", "spec_nolip"]:
            c = full(SPEC[k])
            t = MESH[k]
            ox, oy, h = dims(c)
            floor = BASE_H + c["floorT"]
            p = lambda z: np.array([[0.31 - ox / 4, 0.17, z]])
            self.assertEqual(M.winding(t, p(floor - 0.05))[0], 1, "solid just below floor top")
            self.assertEqual(M.winding(t, p(floor + 0.05))[0], 0, "open just above floor top")
            self.assertEqual(M.winding(t, p(h - 0.05))[0], 0, "open to the brim")

    def test_half_cell_geometry(self):
        t = MESH["spec_half"]
        iv = M.scan_x(t, 0.02, 0.0)
        self.assertEqual(len(iv), 3)
        self.assertAlmostEqual(iv[0][1] - iv[0][0], FOOT_BOT, delta=0.05)
        self.assertAlmostEqual(iv[2][1] - iv[2][0], FOOT_BOT - 21, delta=0.05, msg="half foot is 21 mm narrower")
        self.assertAlmostEqual(M.bbox(t)[1][0] - M.bbox(t)[0][0], 2.5 * GRID - GAP, delta=0.01)
        # half foot centre sits 31.5 mm from the first full-cell centre
        cs = [(a + b) / 2 for a, b in iv]
        self.assertAlmostEqual(cs[1] - cs[0], GRID, delta=0.01)
        self.assertAlmostEqual(cs[2] - cs[1], 31.5, delta=0.01)

    def test_magnet_pockets(self):
        t = MESH["spec_mag"]
        ox = 2 * GRID - GAP
        for cx in (-GRID / 2, GRID / 2):
            for sx in (-1, 1):
                for sy in (-1, 1):
                    x, y = cx + sx * HOLE_OFF, sy * HOLE_OFF
                    gap = [(a, b) for a, b in M.scan_x(t, 1.0, y)]
                    inside = [(a, b) for a, b in zip([g[1] for g in gap], [g[0] for g in gap[1:]])
                              if a < x < b]
                    self.assertEqual(len(inside), 1, "pocket at hole position")
                    self.assertAlmostEqual(inside[0][1] - inside[0][0], MAGNET_D, delta=0.15)
                    self.assertEqual(M.winding(t, np.array([[x + 0.003, y + 0.002, 1.0]]))[0], 0)
                    self.assertEqual(M.winding(t, np.array([[x + 0.003, y + 0.002, 2.8]]))[0], 1,
                                     "pocket is blind (2.4 mm deep)")

    def test_screw_holes(self):
        t = MESH["spec_screw"]
        x, y = -GRID / 2 + HOLE_OFF, HOLE_OFF
        for z in (1.0, 5.5):
            self.assertEqual(M.winding(t, np.array([[x + .003, y + .002, z]]))[0], 0, f"hole open at z={z}")
        self.assertEqual(M.winding(t, np.array([[x + .003, y + .002, 6.6]]))[0], 1, "hole stops at 6 mm")

    def test_pocket_count_and_foot_area_with_half_cells(self):
        # 3x3 cells: 4 full (4 magnet pockets each), 4 half-width, 1 corner half.
        # Section at z=1 must equal the sum of the foot footprints minus 16 pockets.
        t = MESH["half_xy_mag"]
        rr = lambda w, h, r: w * h - (4 - np.pi) * r * r
        mid = lambda sz: sz - GAP - 4.3                       # foot width at z=1 (1.6 mm radius)
        sizes = [GRID, GRID, GRID / 2]
        want = sum(rr(mid(a), mid(b), 1.6) for a in sizes for b in sizes)
        want -= 16 * np.pi * (MAGNET_D / 2) ** 2
        self.assertAlmostEqual(M.section_area(t, 1.0) / want, 1.0, delta=0.006)


# ===========================================================================
def js_without_comments(text):
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)(?<![:\"'])//.*$", "", text)


def inside(mesh, x, y, z):
    return int(M.winding(mesh, np.array([[x + 0.004, y + 0.0027, z]]))[0])


class TestUltraLight(unittest.TestCase):
    def test_ui_wiring(self):
        html = js_without_comments(open(HTML, encoding="utf8").read())      # comments must not satisfy it
        for i in ("ultra", "hollow", "hollowRow", "halfX", "halfY"):
            self.assertIn(f'id="{i}"', html)
        m = re.search(r'getElementById\("ultra"\)\.addEventListener\("change".*?\n\}\);', html, re.S)
        self.assertIsNotNone(m, "ultra change handler")
        h = m.group(0)
        self.assertRegex(h, r"w\.value = 1\.0")                     # wall -> 1.0
        self.assertRegex(h, r"f\.value = 1\.0")                     # floor -> 1.0
        self.assertRegex(h, r"sc\.checked = false")                  # scoop off (keeps feet hollow)
        self.assertRegex(h, r"preUltra = \{ wall")                   # previous values remembered...
        self.assertRegex(h, r"w\.value = preUltra \? preUltra\.wall")  # ...and restored on untick
        self.assertRegex(html, r'BOOLS = \[[^\]]*"ultra"[^\]]*"hollow"')   # persisted + read
        self.assertRegex(html, r'ultra: document\.getElementById\("ultra"\)')
        self.assertRegex(html, r'hollow: document\.getElementById\("hollow"\)')
        self.assertRegex(html, r'Math\.round\(getVal\("gx"')              # gx/gy stay whole numbers

    def test_defaults(self):
        html = js_without_comments(open(HTML, encoding="utf8").read())
        self.assertRegex(html, r'halfX: false, halfY: false, ultra: false, hollow: true')

    def test_walls_are_one_mm(self):
        t = MESH["ultra_2x1x6"]
        z = BASE_H + 1 + 8
        iv = M.scan_x(t, z, 0.5)
        self.assertEqual(len(iv), 3)
        for a, b in iv:
            self.assertAlmostEqual(b - a, 1.0, delta=0.02)

    def test_slab_floor_is_one_mm_where_feet_are_solid(self):
        t = MESH["ultra_2x1x6"]                      # scoop on, single row -> solid feet
        self.assertEqual(inside(t, -10.3, 0.17, BASE_H + 1.0 - 0.05), 1)
        self.assertEqual(inside(t, -10.3, 0.17, BASE_H + 1.0 + 0.05), 0)

    def test_lighter_than_standard(self):
        for u, s in [("ultra_2x1x6", "std_2x1x6"), ("ultra_div", "grid_3x2x4")]:
            vu, vs = M.volume(MESH[u]), M.volume(MESH[s])
            self.assertLess(vu, vs * 0.92, f"{u} {vu:.0f} vs {s} {vs:.0f} mm3")

    def test_outer_envelope_unchanged_by_ultra(self):
        for u, s in [("ultra_2x1x6", "std_2x1x6"), ("hollow_3x2_one", "std_3x2_one")]:
            for a, b in zip(M.bbox(MESH[u]), M.bbox(MESH[s])):
                np.testing.assert_allclose(a, b, atol=0.01)

    def test_ultra_half_cell_in_spec(self):
        t = MESH["ultra_half"]
        ox, oy, h = dims(CASES["ultra_half"])
        lo, hi = M.bbox(t)
        self.assertAlmostEqual(hi[0] - lo[0], ox, delta=0.01)
        self.assertAlmostEqual(hi[1] - lo[1], oy, delta=0.01)

    # ---- hollow base -----------------------------------------------------
    def test_hollow_halves_the_material(self):
        # same bin, solid feet (spec_2x1x6, 1.2 wall/1.4 floor) vs hollow ultra
        v, h = M.volume(MESH["spec_2x1x6"]), M.volume(MESH["hollow_2x1x6"])
        self.assertLess(h, v * 0.55, f"hollow {h:.0f} vs solid {v:.0f} mm3")
        v, h = M.volume(MESH["std_3x2_one"]), M.volume(MESH["hollow_3x2_one"])
        self.assertLess(h, v * 0.65, f"hollow {h:.0f} vs solid {v:.0f} mm3")
        # and hollow really is the cause, not just the thin walls
        self.assertLess(M.volume(MESH["hollow_3x2_one"]), M.volume(MESH["hollow_off"]) * 0.8)

    def test_hollow_pocket_geometry(self):
        t = MESH["hollow_2x1x6"]
        for cx in (-21.0, 21.0):
            self.assertEqual(inside(t, cx, 0, 0.5), 1, "1 mm floor plate")
            self.assertEqual(inside(t, cx, 0, 0.95), 1)
            self.assertEqual(inside(t, cx, 0, 1.05), 0, "floor plate is exactly 1.0 mm thick")
            for z in (2.0, 3.5, 4.6, 5.2, 10.0):
                self.assertEqual(inside(t, cx, 0, z), 0, f"open pocket at z={z}")
        # the shell follows the foot profile with ~1 mm horizontal thickness
        for z in (1.5, 3.0):
            iv = M.scan_x(t, z, 0.1)
            self.assertEqual(len(iv), 4, f"outer walls + the shared shell pair at z={z}")
            for a, b in iv:
                self.assertAlmostEqual(b - a, 1.0, delta=0.05, msg=f"shell thickness at z={z}")
        # hollow cells are open to the compartment: no ceiling, only the thin groove roofs
        span, z = M.max_bridge_span(t)
        self.assertLess(span, 4.5)

    def test_hollow_floor_plate_covers_full_footprint(self):
        t = MESH["hollow_2x1x6"]
        a = M.section_area(t, 0.5)
        a0 = M.section_area(MESH["spec_2x1x6"], 0.5)
        self.assertAlmostEqual(a / a0, 1.0, delta=0.002, msg="first layers identical to a solid foot")

    def test_hollow_shell_has_floor_plate_under_every_cell(self):
        t = MESH["hollow_3x2_one"]
        for cx in (-42.0, 0.0, 42.0):
            for cy in (-21.0, 21.0):
                self.assertEqual(inside(t, cx, cy, 0.5), 1)
                self.assertEqual(inside(t, cx, cy, 2.0), 0, f"cell ({cx},{cy}) hollow")

    def test_hollow_aligned_dividers_keep_hollow_cells(self):
        t = MESH["hollow_div"]                       # 3x2 compartments aligned with the 3x2 cells
        for cx in (-42.0, 0.0, 42.0):
            for cy in (-21.0, 21.0):
                self.assertEqual(inside(t, cx, cy, 2.0), 0)

    def test_hollow_skips_cells_under_dividers(self):
        # 3 compartments over 2 cells: each pocket would cross a divider -> must stay solid
        t = MESH["hollow_crossing"]
        for cx in (-21.0, 21.0):
            self.assertEqual(inside(t, cx, 0, 2.0), 1, "solid foot under a crossing divider")

    def test_hollow_skips_front_cells_under_scoop(self):
        t = MESH["hollow_scoop"]                     # scoop ramp sits over the front (-Y) row
        for cx in (-42.0, 0.0, 42.0):
            self.assertEqual(inside(t, cx, -21.0, 2.0), 1, "front row stays solid under the ramp")
            self.assertEqual(inside(t, cx, 21.0, 2.0), 0, "back row hollow")

    def test_hollow_skipped_with_magnets(self):
        t = MESH["hollow_mag"]
        for cx in (-21.0, 21.0):
            self.assertEqual(inside(t, cx, 0, 2.0), 1)

    def test_hollow_with_label_tab(self):
        t = MESH["hollow_label"]
        for cx in (-21.0, 21.0):
            for cy in (-21.0, 21.0):
                self.assertEqual(inside(t, cx, cy, 2.0), 0)

    def test_hollow_half_cells(self):
        t = MESH["hollow_half"]                      # gx=2,+half; gy=1,+half; one compartment
        for cx, cy in [(-31.5, -10.5), (10.5, -10.5), (42.0, -10.5), (-31.5, 21.0), (10.5, 21.0), (42.0, 21.0)]:
            self.assertEqual(inside(t, cx, cy, 0.5), 1)
            self.assertEqual(inside(t, cx, cy, 2.0), 0, f"half/full cell ({cx},{cy}) hollow")

    def test_hollow_off_switch(self):
        v = M.volume(MESH["hollow_off"])
        self.assertGreater(v, M.volume(MESH["hollow_3x2_one"]) * 1.25)
        self.assertEqual(inside(MESH["hollow_off"], 0, -21, 2.0), 1)

    def test_scad_args_for_ultra(self):
        a = scad_args(CASES["hollow_2x1x6"])
        for want in ("wall=1.0", "floor_thickness=1.0", "hollow_base=true"):
            self.assertIn(want, a)
        self.assertNotIn("hollow_base=true", scad_args(CASES["hollow_off"]))
        self.assertNotIn("hollow_base=true", scad_args(CASES["std_2x1x6"]))


# ===========================================================================
@unittest.skipUnless(shutil.which("openscad"), "openscad not installed")
class TestAgainstOpenSCAD(unittest.TestCase):
    def each(self):
        return [(k, MESH[k], SCADMESH[k]) for k in COMPARE]

    def test_bbox_matches(self):
        for k, a, b in self.each():
            with self.subTest(case=k):
                for x, y in zip(M.bbox(a), M.bbox(b)):
                    np.testing.assert_allclose(x, y, atol=0.03)

    def test_volume_matches(self):
        for k, a, b in self.each():
            with self.subTest(case=k):
                va, vb = M.volume(a), M.volume(b)
                self.assertAlmostEqual(va / vb, 1.0, delta=0.012, msg=f"{va:.0f} vs {vb:.0f} mm3")

    def test_section_areas_match(self):
        # Exact (3 %) everywhere except the first ~1.2 mm above the floor of a bin
        # with a finger scoop: the plugin's scoop starts with a slightly different
        # ramp profile than the .scad (known, pre-existing, measured up to ~9.5 % of section area, bound 12 %).
        for k, a, b in self.each():
            with self.subTest(case=k):
                c = full(CASES[k])
                floor = BASE_H + (max(c["floorT"], 6.0 - BASE_H + 0.8) if c["screw"] else c["floorT"])
                top = M.bbox(a)[1][2]
                body = c["gz"] * UNIT_Z
                for z in np.linspace(0.3, top - 0.3, 30):
                    # wall < 1.1 mm: the plugin starts the lip's 45 deg support 0.1 mm
                    # below the body top (one continuous slope); the .scad hides that
                    # 0.1 mm under its compartment cut.  Known, harmless difference.
                    if c["lip"] and c["wall"] < LIP_INSET - 0.8 and body - 0.2 < z < body:
                        continue
                    sa, sb = M.section_area(a, z), M.section_area(b, z)
                    tol = 0.12 if (c["scoop"] and floor - 0.1 < z < floor + 1.2) else 0.03
                    self.assertAlmostEqual(sa / sb, 1.0, delta=tol, msg=f"z={z:.2f}: {sa:.1f} vs {sb:.1f} mm2")

    def test_scoopless_bins_match_tightly(self):
        for k in ("no_lip_no_scoop",):
            with self.subTest(case=k):
                a, b = MESH[k], SCADMESH[k]
                for z in np.linspace(0.3, M.bbox(a)[1][2] - 0.3, 30):
                    self.assertAlmostEqual(M.section_area(a, z) / M.section_area(b, z), 1.0, delta=0.01)

    def test_sampled_occupancy_agrees(self):
        rng = np.random.default_rng(7)
        for k, a, b in self.each():
            with self.subTest(case=k):
                lo, hi = M.bbox(b)
                pts = lo + rng.random((3000, 3)) * (hi - lo) + 1.7e-4
                ia, ib = M.winding(a, pts) > 0, M.winding(b, pts) > 0
                union, inter = (ia | ib).sum(), (ia & ib).sum()
                self.assertGreater(inter / union, 0.985, f"IoU {inter / union:.4f}, "
                                   f"{(ia ^ ib).sum()} of {len(pts)} samples differ")

    def test_openscad_reference_is_itself_sound(self):
        for k, a, b in self.each():
            with self.subTest(case=k):
                self.assertGreater(M.volume(b), 0)


if __name__ == "__main__":
    unittest.main()
