"""
worm_math.py - Core geometry and drive calculations for worm gears.
Uses GB/T 10085-2018, GB/T 10087-2018, and ISO/TS 14521.
"""

import math
from typing import Dict, Any, Tuple, List, Optional


class WormGearMath:
    """
    Calculate cylindrical worm and wheel geometry and drive properties.
    Supports ZA (Archimedean) and ZN (straight normal) profiles in both helix hands.
    """

    # GB/T 10085-2018 standard module series (mm).
    MODULE_SERIES_1 = [1.0, 1.25, 1.6, 2.0, 2.5, 3.15, 4.0, 5.0, 6.3, 8.0, 10.0, 12.5, 16.0, 20.0, 25.0]
    MODULE_SERIES_2 = [1.5, 1.75, 2.24, 2.8, 3.5, 4.5, 5.5, 7.0, 9.0, 11.2, 14.0, 18.0, 22.4, 28.0]

    # GB/T 10085-2018 standard worm diameter factors q.
    Q_SERIES = [6.3, 7.1, 8.0, 9.0, 10.0, 11.2, 12.5, 14.0, 16.0, 18.0, 20.0, 22.4, 25.0]

    # GB/T 10085-2018 preferred center distances a (mm).
    A_SERIES_1 = [40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500]
    A_SERIES_2 = [45, 56, 71, 90, 112, 140, 180, 224, 280, 355, 450]

    def __init__(
        self,
        m: float,
        z1: int,
        z2: int,
        q: float,
        x2: Optional[float] = None,
        a: Optional[float] = None,
        alpha_deg: float = 20.0,
        worm_type: str = "ZA",
        direction: str = "Right",
        ha_star: float = 1.0,
        c_star: float = 0.2,
        b1: Optional[float] = None,
        b2: Optional[float] = None,
        backlash: Optional[float] = None,
        wheel_chamfer: Optional[float] = None,
        worm_fillet: Optional[float] = None,
        n1: float = 1450.0,
    ):
        """
        :param m: module (mm), with axial module mx = m
        :param z1: worm starts (1, 2, 3, 4, 6)
        :param z2: wheel teeth (at least 17, preferably at least 28)
        :param q: worm diameter factor (q = d1 / m)
        :param x2: wheel profile shift, derived when a is given and x2 is None
        :param a: target center distance (mm), derived from x2 when omitted
        :param alpha_deg: basic pressure angle (usually 20.0 degrees)
        :param worm_type: profile type (ZA Archimedean or ZN straight normal)
        :param direction: helix hand (Right or Left)
        :param ha_star: addendum coefficient (standard 1.0)
        :param c_star: clearance coefficient (standard 0.2)
        :param b1: worm thread length (mm), recommended from GB/T when None
        :param b2: wheel face width (mm), recommended from GB/T when None
        :param backlash: normal backlash jn (mm), default 0.0
        :param wheel_chamfer: wheel end chamfer (mm), defaults to 5% of b2 per side
        :param worm_fillet: worm tip fillet radius (mm), default 0.0
        :param n1: worm input speed (RPM) for sliding velocity and self-locking estimates
        """
        self.m = float(m)
        self.z1 = int(z1)
        self.z2 = int(z2)
        self.q = float(q)
        self.alpha_deg = float(alpha_deg)
        self.worm_type = worm_type.upper() if worm_type else "ZA"
        self.direction = "Left" if "left" in str(direction).lower() else "Right"
        self.ha_star = float(ha_star)
        self.c_star = float(c_star)
        self.n1 = float(n1)

        # Convert between profile shift x2 and center distance a.
        if a is not None and x2 is None:
            self.a_target = float(a)
            self.x2 = (self.a_target / self.m) - 0.5 * (self.q + self.z2)
        elif x2 is not None:
            self.x2 = float(x2)
            self.a_target = 0.5 * self.m * (self.q + self.z2 + 2.0 * self.x2)
        else:
            self.x2 = 0.0
            self.a_target = 0.5 * self.m * (self.q + self.z2)

        self.custom_b1 = b1
        self.custom_b2 = b2
        self.custom_backlash = backlash
        self.custom_wheel_chamfer = wheel_chamfer
        self.custom_worm_fillet = worm_fillet

        # Reject nonfinite inputs, z1 < 1, and m <= 0 before solving.
        # Operations such as z2/z1 or math.ceil(NaN) in _calculate() can raise
        # ZeroDivisionError or ValueError before validation can report a useful message.
        self._input_errors = self._check_inputs()
        self._backlash_ok = True   # Updated from the actual backlash in _calculate().
        self.results = self._calculate() if not self._input_errors else {}

    def _check_inputs(self) -> List[str]:
        """Reject invalid inputs before geometry calculations."""
        errors = []
        numeric = {
            "Module m": self.m,
            "Worm starts z1": self.z1,
            "Wheel teeth z2": self.z2,
            "Diameter factor q": self.q,
            "Pressure angle α": self.alpha_deg,
            "Profile shift coefficient x2": self.x2,
            "Center distance a": self.a_target,
            "Addendum coefficient ha*": self.ha_star,
            "Clearance coefficient c*": self.c_star,
        }
        bad = [
            name for name, val in numeric.items()
            if not isinstance(val, (int, float)) or not math.isfinite(float(val))
        ]
        if bad:
            errors.append("Parameter " + ", ".join(bad) + " must be finite.")
            return errors

        if self.m <= 0.0:
            errors.append(f"Module m must be positive (current: {self.m}).")
        if self.z1 < 1:
            errors.append(f"Worm starts z1 must be at least 1 (current: {self.z1}).")
        if self.z2 < 1:
            errors.append(f"Wheel teeth z2 must be at least 1 (current: {self.z2}).")
        if self.q <= 0.0:
            errors.append(f"Diameter factor q must be positive (current: {self.q}).")
        for label, val in (("b1", self.custom_b1), ("b2", self.custom_b2),
                           ("backlash", self.custom_backlash),
                           ("wheel_chamfer", self.custom_wheel_chamfer),
                           ("worm_fillet", self.custom_worm_fillet)):
            if val is not None:
                try:
                    if not math.isfinite(float(val)):
                        errors.append(f"Parameter {label} must be finite (current: {val}).")
                except (TypeError, ValueError):
                    errors.append(f"Parameter {label} is not a valid number (current: {val}).")
        return errors

    def _calculate(self) -> Dict[str, Any]:
        m = self.m
        z1 = self.z1
        z2 = self.z2
        q = self.q
        x2 = self.x2
        ha_star = self.ha_star
        c_star = self.c_star

        # 1. Kinematic and pitch parameters
        i = z2 / z1
        px = math.pi * m          # Axial pitch
        pz = math.pi * m * z1     # Lead

        # Lead angle gamma
        tan_gamma = z1 / q
        gamma_rad = math.atan(tan_gamma)
        gamma_deg = math.degrees(gamma_rad)
        cos_gamma = math.cos(gamma_rad)
        sin_gamma = math.sin(gamma_rad)

        pn = px * cos_gamma       # Normal pitch
        mn = m * cos_gamma        # Normal module

        # 2. Pressure angle relationships (ZA: 20° axial, ZN: 20° normal)
        alpha_input_rad = math.radians(self.alpha_deg)
        if self.worm_type == "ZA":
            alpha_x_rad = alpha_input_rad
            alpha_x_deg = self.alpha_deg
            tan_alpha_n = math.tan(alpha_x_rad) * cos_gamma
            alpha_n_rad = math.atan(tan_alpha_n)
            alpha_n_deg = math.degrees(alpha_n_rad)
        else:
            # ZN
            alpha_n_rad = alpha_input_rad
            alpha_n_deg = self.alpha_deg
            tan_alpha_x = math.tan(alpha_n_rad) / cos_gamma
            alpha_x_rad = math.atan(tan_alpha_x)
            alpha_x_deg = math.degrees(alpha_x_rad)

        # 3. Worm dimensions
        d1 = q * m                                      # Pitch diameter
        ha1 = ha_star * m                               # Addendum
        hf1 = (ha_star + c_star) * m                    # Dedendum
        h1 = ha1 + hf1                                  # Whole depth
        da1 = d1 + 2.0 * ha1                            # Outside diameter = m * (q + 2)
        df1 = d1 - 2.0 * hf1                            # Root diameter = m * (q - 2.4)
        c = c_star * m                                  # Tip clearance
        da0 = da1 + 2.0 * c                             # Cutter tip diameter (worm outside diameter plus tip clearance allowance)

        # 4. Worm wheel dimensions
        d2 = z2 * m                                     # Pitch diameter
        a = 0.5 * m * (q + z2 + 2.0 * x2)              # Actual center distance

        ha2 = (ha_star + x2) * m                        # Addendum
        hf2 = (ha_star + c_star - x2) * m               # Dedendum
        h2 = ha2 + hf2                                  # Whole depth

        # Clearance margin between the wheel tip and worm root after profile shift.
        # A standard design satisfies ha2 + c == hf1, giving zero margin. When x2 differs from zero,
        # a negative margin indicates interference and must be reported.
        clearance_margin = hf1 - ha2 - c

        da2 = d2 + 2.0 * ha2                            # Throat diameter (tooth tip diameter at the center plane)
        df2 = d2 - 2.0 * hf2                            # Root diameter
        rg2 = a - 0.5 * da2                             # Wheel throat generating radius = 0.5 * m * (q - 2)
        rf2 = a - 0.5 * df2                             # Wheel root arc radius = 0.5 * da0

        # Maximum wheel outside diameter de2
        if z1 <= 3:
            de2_max = da2 + 1.5 * m
        else:
            de2_max = da2 + 1.0 * m
        de2 = round(de2_max, 2)

        # Chord length of the wheel throat contact envelope along the worm axis.
        r_worm_tip = da1 / 2.0
        r_wheel_tip = de2 / 2.0
        y_dist = a - r_worm_tip
        if r_wheel_tip > y_dist:
            throat_chord = 2.0 * math.sqrt(r_wheel_tip**2 - y_dist**2)
        else:
            throat_chord = 0.0

        # Minimum effective worm thread length b1_min from GB/T 10085, for engagement only.
        if z1 <= 2:
            b1_min = (11.0 + 0.06 * z2) * m
        elif z1 == 3:
            b1_min = (12.5 + 0.09 * z2) * m
        else:
            b1_min = (13.0 + 0.10 * z2) * m

        # Keep the wheel engaged with full worm threads during entry and exit to avoid truncated ends.
        # Cover the throat chord and allow around 0.75–1.0 axial pitches at each end plus the chamfer.
        b1_rec = max(math.ceil(b1_min), math.ceil(throat_chord + 1.5 * px), math.ceil(18.0 * m))
        b1 = float(self.custom_b1) if self.custom_b1 is not None else b1_rec

        # Tooth thickness and tooth space width
        sx0 = 0.5 * math.pi * m                         # Nominal axial tooth thickness
        ex0 = 0.5 * math.pi * m                         # Nominal axial tooth space width
        sn0 = sx0 * cos_gamma                           # Nominal normal tooth thickness
        en0 = ex0 * cos_gamma                           # Nominal normal tooth space width

        # Wheel face width b2
        if z1 <= 2:
            b2_max = 0.75 * da1
        elif z1 == 3:
            b2_max = 0.70 * da1
        else:
            b2_max = 0.67 * da1

        b2_rec = 0.65 * da1
        b2 = float(self.custom_b2) if self.custom_b2 is not None else round(b2_rec, 1)

        # Throat wrap angle 2*delta
        sin_delta = min(1.0, max(0.0, (b2 / 2.0) / rg2 if rg2 > 1e-4 else 0.5))
        delta_deg = math.degrees(math.asin(sin_delta))
        wrap_angle_2delta_deg = 2.0 * delta_deg

        # 5. Finishing features: backlash, wheel chamfer, and worm fillet
        if self.custom_backlash is not None:
            jn = max(0.0, float(self.custom_backlash))
        else:
            jn = 0.0

        cos_alpha_n = math.cos(alpha_n_rad)
        jx = (jn / (cos_alpha_n * cos_gamma)) if (cos_alpha_n * cos_gamma) > 1e-6 else 0.0
        sx_eff = sx0 - jx
        # Backlash must leave positive tooth thickness to avoid self-intersection.
        self._backlash_ok = sx_eff > 0.05 * sx0
        # Wheel end chamfer, defaulting to 5% of b2 per side.
        if self.custom_wheel_chamfer is not None:
            wheel_chamfer_c = max(0.0, float(self.custom_wheel_chamfer))
        else:
            wheel_chamfer_c = round(0.05 * b2, 2)

        # Worm tip fillet, defaulting to 0.0 mm.
        if self.custom_worm_fillet is not None:
            worm_fillet_r = max(0.0, float(self.custom_worm_fillet))
        else:
            worm_fillet_r = 0.0

        # 6. Sliding velocity, friction, and self-locking check (ISO/TS 14521)
        v1 = (math.pi * d1 * self.n1) / 60000.0         # Worm pitch-line speed (m/s)
        vs = v1 / cos_gamma                             # Relative mesh sliding speed (m/s)
        n2 = self.n1 / i                                # Wheel speed (RPM)
        v2 = (math.pi * d2 * n2) / 60000.0              # Wheel pitch-line speed (m/s)

        # Static and dynamic friction coefficients (ISO/TS 14521 and Mechanical Design Handbook).
        # Assume 0.115 for starting friction, within the typical 0.10–0.15 range for bronze and steel with boundary lubrication or at rest.
        mu_static = 0.115
        rho_static_rad = math.atan(mu_static / cos_alpha_n)
        rho_static_deg = math.degrees(rho_static_rad)

        # Dynamic friction decreases with relative sliding speed.
        mu_z = 0.02 + 0.06 / (1.0 + 0.8 * (vs ** 0.7))
        rho_prime_rad = math.atan(mu_z / cos_alpha_n)
        rho_prime_deg = math.degrees(rho_prime_rad)

        # Forward drive efficiency with the worm driving.
        denom = math.tan(gamma_rad + rho_prime_rad)
        eta_mesh = (math.tan(gamma_rad) / denom) if denom > 1e-6 else 0.0
        eta_mesh = max(0.0, min(0.98, eta_mesh))

        # Reverse efficiency and self-locking estimates based on Mechanical Design Handbook, Vol. 3, and ISO/TR 14521.
        # 1. Predicted strong self-locking: lead angle γ ≤ 3.5°.
        # 2. Predicted static self-locking: 3.5° < γ ≤ 6.5° or γ ≤ ρ'_static.
        #    Common for single-start worms. Sustained vibration can cause slip even when stationary backdriving is prevented.
        # 3. Marginal self-locking: 6.5° < γ ≤ 8.5°. Disturbance can cause reversal at low reverse efficiency.
        # 4. Backdrivable: γ > 8.5°, commonly with z1 ≥ 2.
        denom_rev = math.tan(gamma_rad)
        if gamma_deg <= 3.5:
            lock_status = f"Strong self-locking estimate (γ={gamma_deg:.2f}° ≤ 3.5°)"
            self_locking = True
            eta_reverse = 0.0
        elif gamma_deg <= max(6.5, rho_static_deg) or (z1 == 1 and gamma_deg <= 7.0):
            lock_status = f"Static self-locking estimate (γ={gamma_deg:.2f}°)"
            self_locking = True
            eta_reverse = 0.0
        elif gamma_deg <= 8.5:
            lock_status = f"Marginal self-locking, may slip (γ={gamma_deg:.2f}°)"
            self_locking = False
            eta_reverse = max(0.0, math.tan(gamma_rad - rho_prime_rad) / denom_rev) if denom_rev > 1e-6 else 0.0
        else:
            lock_status = f"Backdrivable (γ={gamma_deg:.2f}°)"
            self_locking = False
            eta_reverse = max(0.0, math.tan(gamma_rad - rho_prime_rad) / denom_rev) if denom_rev > 1e-6 else 0.0

        return {
            # Basic kinematics
            "module_m": round(m, 4),
            "normal_module_mn": round(mn, 4),
            "starts_z1": z1,
            "teeth_z2": z2,
            "ratio_i": round(i, 4),
            "diameter_factor_q": round(q, 4),
            "profile_shift_x2": round(x2, 4),
            "center_distance_a": round(a, 4),
            "worm_type": self.worm_type,
            "direction": self.direction,

            # Angles and pitch
            "lead_angle_gamma_deg": round(gamma_deg, 4),
            "lead_angle_gamma_rad": round(gamma_rad, 6),
            "axial_pitch_px": round(px, 4),
            "lead_pz": round(pz, 4),
            "normal_pitch_pn": round(pn, 4),
            "pressure_angle_normal_deg": round(alpha_n_deg, 4),
            "pressure_angle_axial_deg": round(alpha_x_deg, 4),

            # Tooth profile parameters
            "ha_star": ha_star,
            "c_star": c_star,
            "clearance_c": round(c, 4),
            "addendum_ha1": round(ha1, 4),
            "dedendum_hf1": round(hf1, 4),
            "tooth_depth_h1": round(h1, 4),
            "addendum_ha2": round(ha2, 4),
            "dedendum_hf2": round(hf2, 4),
            "tooth_depth_h2": round(h2, 4),

            # Worm dimensions (mm)
            "worm_pitch_diameter_d1": round(d1, 4),
            "worm_tip_diameter_da1": round(da1, 4),
            "worm_root_diameter_df1": round(df1, 4),
            "hob_tip_diameter_da0": round(da0, 4),
            "worm_length_b1": round(b1, 2),
            "worm_length_b1_min": round(b1_min, 2),
            "worm_length_b1_rec": round(b1_rec, 2),
            "worm_nominal_thickness_sx": round(sx0, 4),
            "worm_effective_thickness_sx": round(sx_eff, 4),
            "worm_normal_space_en": round(en0, 4),

            # Wheel dimensions (mm)
            "wheel_pitch_diameter_d2": round(d2, 4),
            "wheel_throat_diameter_da2": round(da2, 4),
            "wheel_tip_diameter_de2": round(de2, 4),
            "wheel_root_diameter_df2": round(df2, 4),
            "wheel_throat_radius_rg2": round(rg2, 4),
            "wheel_root_arc_radius_rf2": round(rf2, 4),
            "wheel_throat_chord": round(throat_chord, 2),
            "wheel_face_width_b2": round(b2, 2),
            "wheel_face_width_b2_max": round(b2_max, 2),
            "wheel_wrap_angle_2delta_deg": round(wrap_angle_2delta_deg, 2),
            "tip_clearance_margin": round(clearance_margin, 4),

            # Manufacturing and finishing
            "normal_backlash_jn": round(jn, 4),
            "axial_backlash_jx": round(jx, 4),
            "wheel_chamfer_c": round(wheel_chamfer_c, 3),
            "worm_fillet_r": round(worm_fillet_r, 3),

            # Drive properties and self-locking
            "sliding_velocity_vs_ms": round(vs, 4),
            "wheel_linear_velocity_v2_ms": round(v2, 4),
            "friction_angle_rho_deg": round(rho_prime_deg, 4),
            "mesh_efficiency_eta": round(eta_mesh, 4),
            "is_self_locking": self_locking,
            "self_locking_status": lock_status,
        }

    def validate(self) -> Tuple[bool, List[str], List[str]]:
        """Validate the parameters and return (is_valid, errors, warnings)."""
        errors = []
        warnings = []
        res = self.results

        # ---- 0. Invalid inputs were rejected at construction. The result table is empty. ----
        if self._input_errors:
            return False, list(self._input_errors), []

        # ---- 1. Basic parameters ----
        if self.m <= 0:
            errors.append(f"Module m must be positive (current: {self.m}).")
        elif not self._in_series(self.m, self.MODULE_SERIES_1 + self.MODULE_SERIES_2):
            warnings.append(f"Module m = {self.m} is outside the GB/T 10085 standard series.")

        if self.z1 < 1:
            errors.append(f"Worm starts z1 = {self.z1} must be at least 1.")
        elif self.z1 > 6:
            errors.append(f"Worm starts z1 = {self.z1} exceeds the supported range of 1–6.")
        elif self.z1 not in [1, 2, 3, 4, 6]:
            warnings.append(f"Worm starts z1 = {self.z1} is uncommon. Preferred start counts are 1, 2, 4, or 6.")

        if self.z2 < 17:
            errors.append(f"Wheel teeth z2 = {self.z2} is below 17 and would cause severe undercut.")
        elif self.z2 < 28:
            warnings.append(f"Wheel teeth z2 = {self.z2} is below 28. Consider positive profile shift x2 to reduce undercut.")

        if self.q <= 2.4:
            errors.append(f"Diameter factor q = {self.q} must exceed 2.4 to keep the worm root diameter positive.")
        elif not self._in_series(self.q, self.Q_SERIES):
            warnings.append(f"Diameter factor q = {self.q} is outside the GB/T 10085 preferred series.")

        if abs(self.x2) > 1.0:
            warnings.append(f"Profile shift |x2| = {abs(self.x2):.2f} exceeds 1.0. A common range is [-0.5, +0.5].")

        # ---- 2. Axial length and face width bounds, including previously omitted minimums ----
        if res["worm_length_b1"] <= 0.0:
            errors.append(
                f"Worm thread length b1 = {res['worm_length_b1']} mm must be positive "
                f"(recommended: {res['worm_length_b1_rec']} mm)."
            )
        if res["wheel_face_width_b2"] <= 0.0:
            errors.append(
                f"Wheel face width b2 = {res['wheel_face_width_b2']} mm must be positive."
            )

        if res["worm_length_b1"] > 0.0 and res["worm_length_b1"] < res["wheel_throat_chord"]:
            errors.append(
                f"Worm thread length b1 = {res['worm_length_b1']} mm is shorter than the throat engagement chord of "
                f"{res['wheel_throat_chord']} mm. Engagement at the ends would be truncated. "
                f"Use b1 ≥ {res['worm_length_b1_rec']} mm."
            )

        if res["wheel_face_width_b2"] > res["wheel_face_width_b2_max"]:
            errors.append(
                f"Wheel face width b2 = {res['wheel_face_width_b2']} mm exceeds the standard limit of "
                f"{res['wheel_face_width_b2_max']} mm and would leave thin tooth tips."
            )

        # ---- 3. Finishing feature checks ----
        if res["wheel_chamfer_c"] >= res["wheel_face_width_b2"] / 2.0:
            errors.append(
                f"Wheel end chamfer of {res['wheel_chamfer_c']} mm must be less than half the face width "
                f"({res['wheel_face_width_b2'] / 2.0:.2f} mm)."
            )

        if res["normal_backlash_jn"] > 0.0 and not self._backlash_ok:
            errors.append(
                f"Normal backlash jn = {res['normal_backlash_jn']} mm is too large. "
                f"Axial backlash jx = {res['axial_backlash_jx']} mm consumes most of the nominal tooth thickness of "
                f"{res['worm_nominal_thickness_sx']} mm and would cause self-intersection."
            )

        if res["worm_fillet_r"] > 0.0:
            fillet_max = 0.35 * self.m
            if res["worm_fillet_r"] > fillet_max:
                warnings.append(
                    f"Worm tip fillet of {res['worm_fillet_r']} mm exceeds the limit of "
                    f"{fillet_max:.3f} mm (0.35m). The applied radius will be {fillet_max:.3f} mm."
                )

        # ---- 4. Tip clearance after profile shift ----
        # After profile shift, ha2 + c differs from hf1. Positive shift can move the wheel tip into the worm root.
        # Positive shift is also used to match center distances and control undercut,
        # so report the margin as a warning and allow generation to continue.
        margin = res["tip_clearance_margin"]
        if margin < -0.05 * max(abs(res["clearance_c"]), 1e-6):
            warnings.append(
                f"Positive profile shift x2 = {self.x2:+.3f} reduces clearance between the wheel tip and worm root by "
                f"{abs(margin):.4f} mm (standard clearance c = {res['clearance_c']} mm). "
                f"If the assembled parts interfere, reduce x2 or recalculate using specified center distance."
            )
        elif abs(margin) > 1e-6:
            warnings.append(
                f"Profile shift x2 = {self.x2:+.3f} changes clearance from the standard value by "
                f"{margin:+.4f} mm (extra clearance)."
            )

        # ---- 5. Undercut check ----
        alpha_x_rad = math.radians(res["pressure_angle_axial_deg"])
        x2_min = 1.0 - (self.z2 * (math.sin(alpha_x_rad) ** 2)) / 2.0
        if self.x2 < x2_min - 1e-4:
            warnings.append(f"x2 = {self.x2:.2f} is below the undercut limit of {x2_min:.2f}.")

        # ---- 6. Excess profile shift and thin roots ----
        if res["dedendum_hf2"] <= 0.0:
            errors.append(
                f"Profile shift x2 = {self.x2:+.3f} is too large. Wheel dedendum hf2 = "
                f"{res['dedendum_hf2']} mm <= 0."
            )

        return len(errors) == 0, errors, warnings

    @staticmethod
    def _in_series(value: float, series: List[float], tol: float = 1e-6) -> bool:
        """Compare standard series values within a tolerance to allow for floating-point input error."""
        return any(abs(value - s) <= tol * max(1.0, abs(s)) for s in series)

    def to_dict(self) -> Dict[str, Any]:
        return self.results

    def summary_html(self) -> str:
        """Build the compact HTML summary for the Fusion dialog."""
        res = self.results
        valid, errors, warnings = self.validate()

        # When invalid inputs leave results empty, show the validation errors without looking up missing keys.
        if not res:
            html = "<font color='red'><b>Input Error:</b></font><br>"
            html += "".join(f"<font color='red'>· {e}</font><br>" for e in errors)
            return html

        lock_color = "#0066cc" if res["is_self_locking"] else "#333333"

        html = f"""
        <table style="width:100%; font-size:12px; border-collapse:collapse; line-height:1.5;">
 <tr><td style="padding:2px 4px;"><b>Ratio i:</b> {res['ratio_i']} ({res['teeth_z2']}/{res['starts_z1']})</td><td style="padding:2px 4px;"><b>Center distance a:</b> {res['center_distance_a']} mm</td></tr>
 <tr><td style="padding:2px 4px;"><b>Lead angle γ:</b> {res['lead_angle_gamma_deg']}°</td><td style="padding:2px 4px;"><b>Profile shift x2:</b> {res['profile_shift_x2']}</td></tr>
 <tr><td style="padding:2px 4px;"><b>Worm tip diameter da1:</b> {res['worm_tip_diameter_da1']} mm</td><td style="padding:2px 4px;"><b>Wheel throat da2:</b> {res['wheel_throat_diameter_da2']} mm</td></tr>
 <tr><td style="padding:2px 4px;"><b>Worm pitch diameter d1:</b> {res['worm_pitch_diameter_d1']} mm</td><td style="padding:2px 4px;"><b>Wheel pitch diameter d2:</b> {res['wheel_pitch_diameter_d2']} mm</td></tr>
 <tr><td style="padding:2px 4px;"><b>Normal module mn:</b> {res['normal_module_mn']} mm</td><td style="padding:2px 4px;"><b>Lead pz:</b> {res['lead_pz']} mm</td></tr>
 <tr><td style="padding:2px 4px;"><b>Normal backlash jn:</b> {res['normal_backlash_jn']} mm</td><td style="padding:2px 4px;"><b>Wheel chamfer:</b> {res['wheel_chamfer_c']} mm</td></tr>
 <tr><td style="padding:2px 4px;"><b>Worm tip fillet:</b> {res['worm_fillet_r']} mm</td><td style="padding:2px 4px;"><b>Theoretical efficiency:</b> {res['mesh_efficiency_eta']*100:.1f}%</td></tr>
 <tr><td style="padding:2px 4px;" colspan="2"><b>Self-locking estimate:</b> <font color="{lock_color}">{res['self_locking_status']}</font></td></tr>
        </table>
        """
        if errors:
            html += f"<br><font color='red'><b>Errors:</b> {'; '.join(errors)}</font>"
        elif warnings:
            html += f"<br><font color='#cc8800'><b>Warnings:</b> {'; '.join(warnings)}</font>"

        return html
