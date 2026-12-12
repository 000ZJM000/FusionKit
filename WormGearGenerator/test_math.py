"""
test_math.py - Unit tests

Coverage:
  1. Geometry, drive calculations, and input validation in worm_math.py.
  2. Conjugate tooth geometry in gear_builder.py.
  3. Assembly transforms and motion link direction in WormGearGenerator.py.

Run the tests with system Python outside Fusion:

    python test_math.py

Replace adsk with a stub for the type annotations, then import the real
worm_math and gear_builder modules.
"""

import math
import os
import re
import sys
import types
import unittest

# Import modules relative to this file regardless of the working directory.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from worm_math import WormGearMath


def _install_adsk_stub():
    """Install an adsk stub so the modules can be imported outside Fusion."""
    if "adsk" in sys.modules:
        return

    class _Any(types.ModuleType):
        def __getattr__(self, name):
            return self

    adsk = _Any("adsk")
    core = _Any("adsk.core")
    fusion = _Any("adsk.fusion")
    adsk.core = core
    adsk.fusion = fusion
    sys.modules.update({"adsk": adsk, "adsk.core": core, "adsk.fusion": fusion})


def _load_gear_builder():
    """Import gear_builder or return None so dependent tests can be skipped."""
    _install_adsk_stub()
    try:
        import gear_builder
        return gear_builder
    except Exception:
        return None


def _read_source(filename):
    """Read source beside this file for source-level assertions."""
    with open(os.path.join(_HERE, filename), encoding="utf-8") as fh:
        return fh.read()


gear_builder = _load_gear_builder()


class TestWormGearMath(unittest.TestCase):

    def test_case_standard_gbt(self):
        """GB/T standard combination (m=4, z1=2, z2=40, q=10, a=100)."""
        gear = WormGearMath(m=4.0, z1=2, z2=40, q=10.0, a=100.0)
        res = gear.to_dict()

        self.assertAlmostEqual(res["profile_shift_x2"], 0.0, places=3)
        self.assertAlmostEqual(res["center_distance_a"], 100.0, places=3)
        self.assertAlmostEqual(res["worm_pitch_diameter_d1"], 40.0, places=3)
        self.assertAlmostEqual(res["wheel_pitch_diameter_d2"], 160.0, places=3)
        self.assertAlmostEqual(res["worm_tip_diameter_da1"], 48.0, places=3)
        self.assertAlmostEqual(res["wheel_throat_diameter_da2"], 168.0, places=3)
        self.assertAlmostEqual(res["wheel_throat_radius_rg2"], 16.0, places=3)
        self.assertAlmostEqual(res["lead_angle_gamma_deg"], 11.3099, places=3)
        self.assertEqual(res["ratio_i"], 20.0)

        valid, errors, _ = gear.validate()
        self.assertTrue(valid, f"Validation failed: {errors}")

    def test_case_self_locking(self):
        """Self-locking reducer example (m=2, z1=1, z2=50, q=18, a=70)."""
        gear = WormGearMath(m=2.0, z1=1, z2=50, q=18.0, a=70.0)
        res = gear.to_dict()

        # x2 = 70/2 - 0.5*(18+50) = +1.0
        self.assertAlmostEqual(res["profile_shift_x2"], 1.0, places=3)
        self.assertTrue(res["lead_angle_gamma_deg"] < 3.5)
        self.assertTrue(res["is_self_locking"])

    def test_center_distance_round_trip(self):
        """Round-tripping a through x2 must preserve the center distance."""
        for a in (40.0, 63.0, 100.0, 125.0):
            g1 = WormGearMath(m=2.0, z1=2, z2=40, q=10.0, a=a)
            x2 = g1.to_dict()["profile_shift_x2"]
            g2 = WormGearMath(m=2.0, z1=2, z2=40, q=10.0, x2=x2)
            self.assertAlmostEqual(g2.to_dict()["center_distance_a"], a, places=6)

    def test_throat_radii_identities(self):
        """Wheel feature radii must satisfy the standard identities."""
        g = WormGearMath(m=2.0, z1=1, z2=30, q=10.0)
        r = g.to_dict()
        # Wheel root arc radius = center distance - wheel root radius.
        self.assertAlmostEqual(
            r["wheel_root_arc_radius_rf2"],
            r["center_distance_a"] - r["wheel_root_diameter_df2"] / 2.0,
            places=6,
        )
        # Wheel root circle must match the cutter tip envelope from the center distance.
        self.assertAlmostEqual(
            r["wheel_root_diameter_df2"],
            2.0 * (r["center_distance_a"] - r["hob_tip_diameter_da0"] / 2.0),
            places=6,
        )
        # Cutter tip diameter = worm tip diameter + 2c.
        self.assertAlmostEqual(
            r["hob_tip_diameter_da0"],
            r["worm_tip_diameter_da1"] + 2.0 * r["clearance_c"],
            places=6,
        )
        # Throat generating radius = center distance - throat radius.
        self.assertAlmostEqual(
            r["wheel_throat_radius_rg2"],
            r["center_distance_a"] - r["wheel_throat_diameter_da2"] / 2.0,
            places=6,
        )
        # Worm root diameter = m(q - 2.4).
        self.assertAlmostEqual(
            r["worm_root_diameter_df1"],
            r["module_m"] * (r["diameter_factor_q"] - 2.0 * (r["ha_star"] + r["c_star"])),
            places=6,
        )

    def test_summary_html(self):
        gear = WormGearMath(m=2.0, z1=1, z2=30, q=10.0)
        html = gear.summary_html()
        self.assertIn("Ratio i", html)
        self.assertIn("Center distance", html)


class TestValidation(unittest.TestCase):
    """Reject invalid inputs, including zero or negative b1 or b2."""

    def _validate(self, **kw):
        base = dict(m=2.0, z1=1, z2=30, q=10.0)
        base.update(kw)
        return WormGearMath(**base).validate()

    def test_reject_non_positive_b1(self):
        for b1 in (0.0, -5.0):
            valid, errors, _ = self._validate(b1=b1)
            self.assertFalse(valid, f"b1={b1} should be rejected")
            self.assertTrue(errors)

    def test_reject_b1_shorter_than_mesh_chord(self):
        valid, errors, _ = self._validate(b1=1.0)
        self.assertFalse(valid)
        self.assertTrue(any("throat engagement chord" in e for e in errors))

    def test_reject_non_positive_b2(self):
        valid, errors, _ = self._validate(b2=0.0)
        self.assertFalse(valid)

    def test_reject_oversized_b2(self):
        valid, errors, _ = self._validate(b2=100.0)
        self.assertFalse(valid)
        self.assertTrue(any("exceeds the standard limit" in e for e in errors))

    def test_reject_oversized_chamfer(self):
        valid, errors, _ = self._validate(wheel_chamfer=50.0)
        self.assertFalse(valid)

    def test_reject_excessive_backlash(self):
        valid, errors, _ = self._validate(backlash=99.0)
        self.assertFalse(valid)

    def test_positive_shift_warns_about_tip_clearance(self):
        """Positive shift reduces tip clearance and should produce a warning without blocking generation."""
        valid, _, warnings = self._validate(x2=1.0)
        self.assertTrue(valid, "Positive shift should pass validation with a warning.")
        self.assertTrue(
            any("clearance" in w for w in warnings),
            f"Positive shift should warn about tip clearance: {warnings}",
        )

    def test_zero_shift_has_no_clearance_warning(self):
        _, _, warnings = self._validate(x2=0.0)
        self.assertFalse(any("clearance" in w for w in warnings), warnings)

    def test_readme_self_locking_example_is_usable(self):
        """The README example should validate (m=2, z1=1, z2=50, q=18, a=70 -> x2=+1.0)."""
        g = WormGearMath(m=2.0, z1=1, z2=50, q=18.0, a=70.0)
        self.assertAlmostEqual(g.to_dict()["profile_shift_x2"], 1.0, places=3)
        valid, errors, _ = g.validate()
        self.assertTrue(valid, f"The self-locking example should pass validation: {errors}")

    def test_negative_shift_is_legal(self):
        valid, _, _ = self._validate(x2=-0.5)
        self.assertTrue(valid)

    def test_reject_q_too_small(self):
        valid, errors, _ = self._validate(q=2.4)
        self.assertFalse(valid)

    def test_reject_out_of_range_z1(self):
        for z1 in (0, 7):
            valid, _, _ = self._validate(z1=z1)
            self.assertFalse(valid, f"z1={z1} should be rejected")

    def test_reject_too_few_teeth(self):
        valid, _, _ = self._validate(z2=16)
        self.assertFalse(valid)

    def test_standard_series_tolerant_to_float_noise(self):
        """Standard-series validation should tolerate input floating-point noise."""
        g = WormGearMath(m=2.0000000000000004, z1=1, z2=30, q=10.000000000000002)
        _, _, warnings = g.validate()
        self.assertFalse(
            any("outside the GB/T 10085 standard series" in w for w in warnings),
            f"Floating-point noise should preserve standard module recognition: {warnings}",
        )

    def test_non_standard_module_warns(self):
        _, _, warnings = self._validate(m=2.03)
        self.assertTrue(any("outside the GB/T 10085 standard series" in w for w in warnings))

    def test_reject_nan(self):
        valid, errors, _ = self._validate(m=float("nan"))
        self.assertFalse(valid)
        self.assertTrue(errors)


@unittest.skipIf(gear_builder is None, "gear_builder could not be imported")
class TestConjugateSectionCurves(unittest.TestCase):
    """Geometry regression tests for the conjugate wheel flank solver.

    The original bracket was narrow (right [-16°,+4°], left [-4°,+16°])
    and sometimes missed the root. Bisection clipped to the bracket limit,
    producing repeated angles, flat spots, or nonmonotonic profiles.
    """

    CASES = [
        dict(m=2.0, z1=1, z2=30, q=10.0),
        dict(m=2.0, z1=4, z2=17, q=6.3),
        dict(m=4.0, z1=2, z2=40, q=10.0),
        dict(m=1.0, z1=1, z2=17, q=6.3),
    ]

    def _sections(self, K=9, **kw):
        params = WormGearMath(**kw).to_dict()
        return gear_builder._compute_section_curves(params, K=K)

    def test_section_count_and_point_count(self):
        for kw in self.CASES:
            secs = self._sections(**kw)
            self.assertEqual(len(secs), 9, f"{kw} has the wrong section count")
            for sd in secs:
                self.assertEqual(len(sd["pts_right"]), 7)
                self.assertEqual(len(sd["pts_left"]), 7)

    def test_no_duplicate_angles_within_flank(self):
        """Profile angles should be distinct to prevent bracket-clipping artifacts."""
        for kw in self.CASES:
            for si, sd in enumerate(self._sections(**kw)):
                for key in ("pts_right", "pts_left"):
                    core = sd[key][:-1]      # The last point closes the tip and shares the previous radius.
                    angs = [math.atan2(y, x) for x, y in core]
                    for i in range(len(angs) - 1):
                        self.assertGreater(
                            abs(angs[i + 1] - angs[i]), 1e-9,
                            f"{kw} section {si} {key} has repeated angles, suggesting bracket clipping",
                        )

    def test_flank_radius_strictly_increasing(self):
        """Profile radii must increase strictly to avoid doubling back."""
        for kw in self.CASES:
            for sd in self._sections(**kw):
                for key in ("pts_right", "pts_left"):
                    rads = [math.hypot(x, y) for x, y in sd[key][:-1]]
                    for i in range(len(rads) - 1):
                        self.assertGreater(
                            rads[i + 1], rads[i],
                            f"{kw} {key} profile radii do not increase monotonically",
                        )

    def test_midplane_flanks_are_mirrored(self):
        """Right and left flanks must mirror each other in the center plane (zk = 0)."""
        for kw in self.CASES:
            mid = self._sections(**kw)[4]        # K=9 puts zk=0 at index 4.
            self.assertAlmostEqual(mid["zk"], 0.0, places=12)
            for i in range(len(mid["pts_right"])):
                xr, yr = mid["pts_right"][i]
                xl, yl = mid["pts_left"][i]
                self.assertAlmostEqual(yr, -yl, places=9, msg=f"{kw} flank Y coordinates are not mirrored at the center plane")
                self.assertAlmostEqual(xr, xl, places=9, msg=f"{kw} flank X coordinates differ at the center plane")

    def test_points_outside_root_reference(self):
        """Profile points must lie at or outside the throat root radius in each section."""
        for kw in self.CASES:
            params = WormGearMath(**kw).to_dict()
            a = params["center_distance_a"] * 0.1
            ra0 = params["hob_tip_diameter_da0"] * 0.1 / 2.0
            for sd in self._sections(**kw):
                zk = sd["zk"]
                r_root = a - math.sqrt(max(0.1, ra0 ** 2 - zk ** 2))
                for key in ("pts_right", "pts_left"):
                    for x, y in sd[key]:
                        self.assertGreaterEqual(
                            math.hypot(x, y) + 1e-9, r_root,
                            f"{kw} {key} flank radius is below the throat root radius",
                        )

    def test_invalid_parameter_raises_instead_of_faking(self):
        """The solver should raise when no valid profile can be found."""
        # A face wider than the outer diameter can leave too little blank radius to fit the profile.
        params = WormGearMath(m=20.0, z1=1, z2=80, q=6.3, b2=400.0).to_dict()
        with self.assertRaises(Exception):
            gear_builder._compute_section_curves(params, K=9)

    def test_blank_outer_radius_helper(self):
        """The blank radius helper must match the revolved outline and be symmetric and nondecreasing with |zk|."""
        for kw in self.CASES:
            params = WormGearMath(**kw).to_dict()
            sc = 0.1
            a = params["center_distance_a"] * sc
            rg = params["wheel_throat_radius_rg2"] * sc
            re2 = params["wheel_tip_diameter_de2"] * sc / 2.0
            b2 = params["wheel_face_width_b2"] * sc

            z_arc = gear_builder._throat_arc_end(a, rg, re2, b2)
            self.assertGreater(z_arc, 0.0)
            self.assertLessEqual(z_arc, b2 / 2.0 + 1e-12)

            # Outer radius at the throat center = a - rg.
            self.assertAlmostEqual(
                gear_builder._blank_outer_radius(a, rg, re2, 0.0, z_arc), a - rg, places=9
            )
            # Beyond the arc, use the outside cylinder radius.
            self.assertAlmostEqual(
                gear_builder._blank_outer_radius(a, rg, re2, b2 / 2.0, z_arc), re2, places=9
            )
            # Left-right symmetry.
            for i in range(21):
                zk = -z_arc + 2.0 * z_arc * i / 20.0
                self.assertAlmostEqual(
                    gear_builder._blank_outer_radius(a, rg, re2, zk, z_arc),
                    gear_builder._blank_outer_radius(a, rg, re2, -zk, z_arc),
                    places=12,
                )
            # Along the throat arc, radius increases with |zk|.
            prev = -1.0
            for i in range(51):
                zk = z_arc * i / 50.0
                r = gear_builder._blank_outer_radius(a, rg, re2, zk, z_arc)
                self.assertGreaterEqual(r + 1e-12, prev, f"{kw} throat arc radius decreased")
                prev = r
            # Radius stays at the outside cylinder radius after the arc.
            for i in range(11):
                zk = z_arc + (b2 / 2.0 - z_arc) * i / 10.0 + 1e-9
                self.assertAlmostEqual(
                    gear_builder._blank_outer_radius(a, rg, re2, zk, z_arc), re2, places=9
                )
            # Return a radius at least as large as the actual blank boundary.
            # Otherwise the loft can miss some blank material and leave residual fins.
            for i in range(201):
                zk = -(b2 / 2.0) + b2 * i / 200.0
                r = gear_builder._blank_outer_radius(a, rg, re2, zk, z_arc)
                if abs(zk) <= z_arc and rg * rg - zk * zk > 0.0:
                    true_r = a - math.sqrt(rg * rg - zk * zk)
                else:
                    true_r = re2
                self.assertGreaterEqual(
                    r + 1e-12, true_r, f"{kw} underestimates the blank radius at zk={zk})"
                )
                # The radius must also stay within the outside cylinder.
                self.assertLessEqual(r, re2 + 1e-12)


class TestAssemblyFrame(unittest.TestCase):
    """Verify the worm assembly basis is a proper rotation that meets two geometric constraints.

    Previous basis errors included:
      * Hand-authored basis columns such as (0,0,1)/(0,±1,0)/(0,0,-1),
        which could yield a reflection (det = -1) that Fusion rejected or mirrored,
        or cause the worm to sit on the wrong side of the blank.
      * Reversed rotation order, which can send the worm axis toward -Z as ψ changes.

    worm_phase.worm_matrix() now forms the basis from matrix multiplication.
    """

    @classmethod
    def setUpClass(cls):
        import worm_phase
        cls.wp = worm_phase

    @staticmethod
    def _cross(a, b):
        return (a[1] * b[2] - a[2] * b[1],
                a[2] * b[0] - a[0] * b[2],
                a[0] * b[1] - a[1] * b[0])

    @staticmethod
    def _det(m):
        a, b, c = m[0]
        d, e, f = m[1]
        g, h, i = m[2]
        return a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)

    @staticmethod
    def _dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def test_phase_is_zero_for_odd_starts(self):
        """Odd-start worms have a crest facing global -X in the base orientation at 0° phase."""
        self.assertAlmostEqual(self.wp.worm_phase_deg(1), 0.0, places=9)
        self.assertAlmostEqual(self.wp.worm_phase_rad(1), 0.0, places=12)
        self.assertAlmostEqual(self.wp.worm_phase_deg(3), 0.0, places=9)

    def test_basis_is_a_proper_rotation(self):
        """Require orthonormal right-handed columns and determinant +1. A determinant of -1 indicates reflection."""
        ax, ay, az = self.wp.worm_basis()
        for name, v in (("ax", ax), ("ay", ay), ("az", az)):
            self.assertAlmostEqual(self._dot(v, v), 1.0, places=12, msg=f"{name} is not a unit vector")
        self.assertAlmostEqual(self._dot(ax, ay), 0.0, places=12)
        self.assertAlmostEqual(self._dot(ax, az), 0.0, places=12)
        self.assertAlmostEqual(self._dot(ay, az), 0.0, places=12)
        chk = self._cross(ax, ay)
        for k in range(3):
            self.assertAlmostEqual(chk[k], az[k], places=12, msg="Basis is not right-handed (ax × ay ≠ az)")
        self.assertAlmostEqual(
            self._det([list(ax), list(ay), list(az)]), 1.0, places=12,
            msg="The determinant must be +1 because -1 indicates a reflection."
        )

    def test_thread_crest_points_to_wheel(self):
        """At local θ=180°, the worm crest must face global -X toward the wheel.

        At z=0, the cutter follows local +X (θ=0), the centerline of the groove.
        The crest is at local -X (θ=180°). R_base = R_X(-90°) maps
        local -X to global -X, so ax points along global +X (1, 0, 0).
        """
        ax, _, _ = self.wp.worm_basis()
        self.assertAlmostEqual(ax[0], 1.0, places=12)
        self.assertAlmostEqual(ax[1], 0.0, places=12)
        self.assertAlmostEqual(ax[2], 0.0, places=12)

    def test_worm_axis_is_global_y(self):
        """The worm axis (local Z) maps to global +Y, perpendicular to wheel axis Z."""
        _, _, az = self.wp.worm_basis()
        self.assertAlmostEqual(az[0], 0.0, places=12)
        self.assertAlmostEqual(az[1], 1.0, places=12)
        self.assertAlmostEqual(az[2], 0.0, places=12)

    def test_basis_comes_from_rotation_matrix_not_handwritten(self):
        """The basis must come from matrix multiplication.

        This guards against sign errors in hand-authored basis columns.
        """
        src = _read_source("worm_phase.py")
        self.assertIn("_matmul(", src)
        self.assertIn("_rot_x(-90.0)", src)
        self.assertIn("_rot_y(", src)
        # worm_basis must derive its axes from matrix columns.
        body = src[src.index("def worm_basis("):]
        body = body[:body.index("def describes_phase(")]
        self.assertIn("worm_matrix(", body)
        self.assertNotIn("math.cos(", body)


class TestSlotHandedness(unittest.TestCase):
    """Regressions for tooth-space handedness and motion link sign.

    MotionLink compares each joint angle about its own axis. The worm is on +Y
    and the wheel is on +Z, so use mesh geometry to determine the sign.
    Check the wheel gap helix slope dθ_wheel/dz:
        Right-hand -> slope > 0 -> set isReversed = True.
        Left-hand  -> slope < 0 -> set isReversed = False.

    The slope rule assumes the assembly basis in mat_trans.
    Reversing the worm axis requires reversing the motion link sign as well.
    """

    CASES = [
        dict(m=2.0, z1=1, z2=30, q=10.0),
        dict(m=4.0, z1=2, z2=40, q=10.0),
    ]

    @staticmethod
    def _slot_centre_deg(section):
        ar = math.degrees(math.atan2(section["pts_right"][0][1], section["pts_right"][0][0]))
        al = math.degrees(math.atan2(section["pts_left"][0][1], section["pts_left"][0][0]))
        return 0.5 * (ar + al)

    def test_slot_helix_slope_sign_matches_handedness(self):
        for kw in self.CASES:
            for direction, expect_positive in (("Right", True), ("Left", False)):
                with self.subTest(direction=direction, **{k: v for k, v in kw.items() if k != "m"}):
                    params = WormGearMath(direction=direction, **kw).to_dict()
                    secs = gear_builder._compute_section_curves(params, K=9)
                    c_first = self._slot_centre_deg(secs[0])
                    c_last = self._slot_centre_deg(secs[-1])
                    z_first = secs[0]["zk"]
                    z_last = secs[-1]["zk"]
                    slope = (c_last - c_first) / (z_last - z_first)
                    if expect_positive:
                        self.assertGreater(slope, 0.0,
                                           f"{direction} handedness should give positive gap slope, got {slope}")
                    else:
                        self.assertLess(slope, 0.0,
                                        f"{direction} handedness should give negative gap slope, got {slope}")

    def test_slot_is_centred_at_midplane_for_both_handedness(self):
        """The center plane gap must be at θ = 0 for either hand."""
        for kw in self.CASES:
            for direction in ("Right", "Left"):
                params = WormGearMath(direction=direction, **kw).to_dict()
                secs = gear_builder._compute_section_curves(params, K=9)
                mid = secs[len(secs) // 2]
                self.assertAlmostEqual(mid["zk"], 0.0, places=12)
                self.assertAlmostEqual(self._slot_centre_deg(mid), 0.0, places=6,
                                       msg=f"{direction} center-plane gap is off center")

    def test_motion_link_reversed_flag_matches_handedness(self):
        """Check the isReversed expression against the geometric sign rule."""
        src = _read_source("WormGearGenerator.py")
        m = re.search(r"ml_input\.isReversed\s*=\s*\(([^)]*)\)", src)
        self.assertIsNotNone(m, "Could not find the ml_input.isReversed expression in the source.")
        expr = m.group(1)
        # Use direction to select True for Right and False for Left.
        self.assertIn("direction", expr, f"isReversed does not read direction: {expr}")
        self.assertIn("Right", expr,
                      f"isReversed should reverse the right-hand worm: {expr}")
        self.assertNotIn("Left", expr,
                         f"isReversed should keep the sign for a left-hand worm: {expr}")


class TestDocIntent(unittest.TestCase):
    """Design intent classification and generation strategy tests.

    A Fusion Part design allows a single component. Calling
    occurrences.addNewComponent raises an error in that document type.
        "Part design documents can contain only one component."
    Verify that intent classification dispatches to a supported creation path.

    Assembly generation used to fail in Part designs without a clear message.
    """

    def setUp(self):
        import doc_intent
        self.di = doc_intent

    # ---------- Enum comparison fallbacks ----------

    @staticmethod
    def _make_intent_types():
        """Simulate a SWIG enum with stable object identity and a qualified __str__.
        <DesignIntentTypes.PartDesignIntentType: 1>"""
        class IntentVal(object):
            def __init__(self, name, val):
                self._name = name
                self._val = val

            def __str__(self):
                return "<DesignIntentTypes.{}: {}>".format(self._name, self._val)

            __repr__ = __str__

        class Types(object):
            PartDesignIntentType = IntentVal("PartDesignIntentType", 0)
            AssemblyDesignIntentType = IntentVal("AssemblyDesignIntentType", 1)
            HybridDesignIntentType = IntentVal("HybridDesignIntentType", 2)

        return Types

    def test_same_intent_identical_object(self):
        T = self._make_intent_types()
        self.assertTrue(self.di.same_intent(T.PartDesignIntentType, T.PartDesignIntentType))

    def test_same_intent_equal_but_distinct_instance(self):
        T = self._make_intent_types()
        other = type(T.PartDesignIntentType)("PartDesignIntentType", 0)
        self.assertTrue(self.di.same_intent(other, T.PartDesignIntentType))

    def test_same_intent_none_and_unknown(self):
        T = self._make_intent_types()
        self.assertFalse(self.di.same_intent(None, T.PartDesignIntentType))
        self.assertFalse(self.di.same_intent(T.PartDesignIntentType, None))
        self.assertFalse(self.di.same_intent(object(), T.PartDesignIntentType))

    # ---------- Design intent classification ----------

    def _design_with(self, intent):
        class D(object):
            pass
        d = D()
        if intent is not None:
            d.designIntent = intent
        return d

    def test_classify_part_assembly_hybrid(self):
        T = self._make_intent_types()
        self.assertEqual(self.di.classify(self._design_with(T.PartDesignIntentType), T), self.di.PART)
        self.assertEqual(self.di.classify(self._design_with(T.AssemblyDesignIntentType), T), self.di.ASSEMBLY)
        self.assertEqual(self.di.classify(self._design_with(T.HybridDesignIntentType), T), self.di.HYBRID)

    def test_classify_unknown_when_intent_unreadable(self):
        """If designIntent is missing or disabled, safely classify it as UNKNOWN."""
        T = self._make_intent_types()

        class Boom(object):
            @property
            def designIntent(self):
                raise RuntimeError("preview not enabled")

        self.assertEqual(self.di.classify(Boom(), T), self.di.UNKNOWN)
        self.assertEqual(self.di.classify(None, T), self.di.UNKNOWN)
        self.assertEqual(self.di.classify(self._design_with(None), T), self.di.UNKNOWN)

    def test_classify_unknown_when_intent_types_missing(self):
        """If DesignIntentTypes is unavailable, return UNKNOWN."""
        T = self._make_intent_types()
        self.assertEqual(self.di.classify(self._design_with(T.PartDesignIntentType), None), self.di.UNKNOWN)

    def test_classify_unknown_for_unrecognised_value(self):
        T = self._make_intent_types()
        weird = type(T.PartDesignIntentType)("SomethingElse", 9)
        self.assertEqual(self.di.classify(self._design_with(weird), T), self.di.UNKNOWN)

    # ---------- Strategy dispatch ----------

    def test_strategy_multi_part(self):
        """Assembly output: position bodies in Part designs and use normal generation elsewhere."""
        self.assertEqual(self.di.strategy_for(self.di.PART, True), self.di.STRATEGY_PART_NO_JOINTS)
        self.assertEqual(self.di.strategy_for(self.di.ASSEMBLY, True), self.di.STRATEGY_NORMAL)
        self.assertEqual(self.di.strategy_for(self.di.HYBRID, True), self.di.STRATEGY_NORMAL)
        self.assertEqual(self.di.strategy_for(self.di.UNKNOWN, True), self.di.STRATEGY_NORMAL)

    def test_strategy_single_part(self):
        """Single part: use the root in Part designs and a new child component elsewhere."""
        self.assertEqual(self.di.strategy_for(self.di.PART, False), self.di.STRATEGY_PART_NO_JOINTS)
        self.assertEqual(self.di.strategy_for(self.di.ASSEMBLY, False), self.di.STRATEGY_NORMAL)
        self.assertEqual(self.di.strategy_for(self.di.UNKNOWN, False), self.di.STRATEGY_NORMAL)

    def test_describe_covers_all_known_kinds(self):
        for kind in (self.di.PART, self.di.ASSEMBLY, self.di.HYBRID, self.di.UNKNOWN):
            self.assertTrue(self.di.describe(kind))
        self.assertEqual(self.di.describe(self.di.PART), "Part Design")
        self.assertEqual(self.di.describe(self.di.ASSEMBLY), "Assembly Design")

    # ---------- Source checks for shared strategy dispatch ----------

    def test_generator_uses_doc_intent_module(self):
        src = _read_source("WormGearGenerator.py")
        self.assertIn("import doc_intent", src)
        self.assertIn("doc_intent.classify(", src)
        # Reject old hard-coded strategy comparisons that could invert a branch.
        self.assertNotIn('doc_kind == "ASSEMBLY"', src)
        self.assertNotIn('doc_kind == "PART"', src)
        self.assertIn("doc_intent.ASSEMBLY", src)

    def test_every_generation_branch_consults_strategy_for(self):
        """All three output branches use the shared strategy.

        Assembly output once inverted a branch after bypassing the shared strategy.
        Check strategy_for in the Assembly, Worm Only, and Wheel Only paths.
        """
        src = _read_source("WormGearGenerator.py")

        def branch_body(marker, next_markers):
            start = src.index(marker)
            end = len(src)
            for nm in next_markers:
                idx = src.find(nm, start + len(marker))
                if idx != -1:
                    end = min(end, idx)
            return src[start:end]

        assembly = branch_body('if is_multi_part:', ['elif "Worm Only" in target_mode:'])
        worm = branch_body('elif "Worm Only" in target_mode:', ['else:', '\n        except'])
        wheel = branch_body('\n            else:\n                # Wheel Only', ['\n        except'])

        self.assertIn("doc_intent.strategy_for(", assembly,
                      "The assembly branch did not call doc_intent.strategy_for.")
        self.assertIn("doc_intent.strategy_for(", worm,
                      "The worm branch did not call doc_intent.strategy_for.")
        self.assertIn("doc_intent.strategy_for(", wheel,
                      "The wheel branch did not call doc_intent.strategy_for.")

    def test_reload_submodules_arity_matches_call_sites(self):
        """Every reload_submodules() call must unpack the number of values returned.

        Adding a fourth return value once left three calls unpacking only three,
        raising ValueError: too many values to unpack.
        """
        src = _read_source("WormGearGenerator.py")
        ret = re.search(r"return\s+([\w\s,]+?)\s*$", src[src.find("def reload_submodules"):], re.M)
        self.assertIsNotNone(ret, "No return statement found in reload_submodules.")
        n_returned = len([t for t in ret.group(1).split(",") if t.strip()])

        for m in re.finditer(r"([\w\s,]+)=\s*reload_submodules\(\)", src):
            targets = [t.strip() for t in m.group(1).split(",") if t.strip()]
            line = src[:m.start()].count("\n") + 1
            self.assertEqual(
                len(targets), n_returned,
                f"Line {line} unpacks {len(targets)} values but the function returns {n_returned} ."
            )


    def test_builders_tolerate_part_design_documents(self):
        """Both modeling modules must call addNewComponent inside try blocks.

        WormGearGenerator handled design intent, but gear_builder also
        creates a temporary component to isolate the loft timeline.
        In a Part design that call used to raise
            "Part design documents can contain only one component,"
        so the fallback still failed. Require error handling around the call.
        """
        for fname in ("gear_builder.py", "worm_builder.py"):
            src = _read_source(fname)
            for m in re.finditer(r"addNewComponent\(", src):
                # The call must be inside a try block.
                head = src[:m.start()]
                line_no = head.count("\n") + 1
                line_indent = len(head.rsplit("\n", 1)[-1]) - len(head.rsplit("\n", 1)[-1].lstrip())
                # Walk back to the nearest statement with less indentation.
                guarded = False
                for line in reversed(head.splitlines()):
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    indent = len(line) - len(line.lstrip())
                    if indent < line_indent:
                        guarded = stripped.startswith("try:")
                        break
                self.assertTrue(
                    guarded,
                    f"{fname} line {line_no} calls addNewComponent outside try. "
                    "Part designs can raise here.",
                )


    def test_fallback_path_applies_worm_assembly_transform(self):
        """The Part design fallback must apply the assembly transform to the worm body.

        Calling w_builder.build_worm(root_comp, ...) creates the worm in the root.
        The component creation transform applies to occurrences only.
        Without a body transform, the worm stays at the origin along global Z,
        on the wheel axis instead of crossing it at x = a.

        Verify in source:
          1. _build_into_root accepts a transform.
          2. Every assembly fallback call passes mat_trans.
          3. _make_worm_transform() builds the assembly pose.
        """
        src = _read_source("WormGearGenerator.py")

        m = re.search(r"def _build_into_root\(([^)]*)\)", src)
        self.assertIsNotNone(m, "_build_into_root definition missing.")
        self.assertIn("transform", m.group(1),
                      "_build_into_root must accept a transform for the assembly fallback.")

        # A fallback call in assembly mode must pass mat_trans.
        asm = src[src.index("if is_multi_part:"):]
        asm = asm[:asm.index('elif "Worm Only" in target_mode:')]
        self.assertIn('_build_into_root("WORM", mat_trans)', asm,
                      "The assembly fallback did not pass mat_trans to the worm.")
        self.assertNotIn('_build_into_root("WORM")\n', asm,
                         "The assembly fallback contains a worm call with no transform.")

        # Share the transform builder across the body and occurrence paths.
        self.assertIn("def _make_worm_transform()", src)
        self.assertIn("_make_worm_transform()", src)

    def test_transform_is_applied_to_body_in_fallback(self):
        """The fallback must apply the given transform to the body.

        Use _insert_body because parametric BRepBodies.add requires
        targetBaseFeature and can raise "A valid targetBaseFeature is required".
        """
        src = _read_source("WormGearGenerator.py")
        body = src[src.index("def _build_into_root("):]
        body = body[:body.index("def _no_joint_message(")]
        self.assertIn("mgr.transform(", body,
                      "The fallback did not transform the worm body.")
        self.assertIn("if transform is None:", body,
                      "The fallback did not check whether a transform was provided.")
        self.assertIn("_insert_body(", body,
                      "The fallback bypassed _insert_body and its BaseFeature handling.")
        # Direct bRepBodies.add calls can fail in parametric designs.
        self.assertNotIn("bRepBodies.add(moved)", body,
                         "The fallback directly calls bRepBodies.add and can fail in parametric designs.")


    def test_generator_uses_simple_phase_formula(self):
        """Use the geometric phase formula from worm_phase.

        An earlier interference-minimization solver could still produce interference.
        Use the geometric relationship between the local thread centerline and global -X.
        """
        src = _read_source("WormGearGenerator.py")
        self.assertIn("import worm_phase", src)
        self.assertIn("worm_phase.worm_phase_rad()", src)
        self.assertIn("worm_phase.worm_basis(", src)
        # Exclude the old numerical solver calls.
        for banned in ("solve_worm_phase", "count_interference", "build_check_geometry"):
            self.assertNotIn(banned, src, f"The generator still refers to {banned}")
        self.assertNotIn("theta1_0 =", src,
                         "Remove the obsolete theta1_0 phase assumption of π/z1.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
