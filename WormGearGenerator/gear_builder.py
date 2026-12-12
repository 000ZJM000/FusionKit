"""
gear_builder.py - Build a worm wheel solid in Fusion.

Conjugate tooth section lofting:
  1. Revolve a solid wheel blank with a throat.
  2. Solve the left and right tooth-space flanks on K parallel sections across
     the face width and connect the points into closed profiles.
  3. Loft the sections into a single tooth-space cutting body.
  4. Insert and circularly pattern the cutter with temporary BRep subtraction for all z2 slots.

All wheel geometry follows this loft workflow.
"""

import math
import adsk.core
import adsk.fusion

# Full generating angle range in radians. The mesh contact angle for supported inputs lies inside it.
# Keep it wide enough to bracket the material boundary without silently clipping to an endpoint.
_GEN_LIMIT = math.radians(60.0)

# Scan at this radian step to bracket the material boundary before bisecting.
_GEN_SCAN_STEP = math.radians(2.0)

# Golden ratio coefficient.
_GOLDEN = 0.6180339887498949

# Interpolate profiles at six radii, excluding the tooth tip closure.
_N_FLANK = 6


def _throat_arc_end(a: float, rg: float, re2: float, b2: float) -> float:
    """Half-width of the throat arc at its end (cm).

    The generating throat circle of radius rg, centered on the worm axis, meets
    the end cylinders at |zk| = sqrt(rg^2 - (a - re2)^2).
    If that intersection lies beyond the face, end the arc at half the face width.
    Share the calculation with build_worm_wheel to keep the loft aligned with the blank.
    """
    term = rg * rg - (a - re2) ** 2
    z_int = math.sqrt(term) if term > 1e-9 else 0.0
    return min(z_int, b2 / 2.0)


def _blank_outer_radius(a: float, rg: float, re2: float, zk: float, z_arc_end: float) -> float:
    """Return the wheel blank outer radius at axial coordinate zk (cm).

    Match the revolved profile, whose radius is nondecreasing with |zk| along the throat:
      - |zk| <= z_arc_end: throat arc radius = a - sqrt(rg^2 - zk^2).
        This equals re2 at the cylinder intersection and is smaller if the face clips the arc.
      - |zk| >  z_arc_end：
        * If z_arc_end < z_int, the throat reaches the edge of a narrow wheel.
          Its largest radius is the throat at z_arc_end.
        * If the throat reaches z_int, the wide wheel ends in cylinders of radius re2.
    """
    if rg > 1e-9 and abs(zk) <= z_arc_end:
        inner = rg * rg - zk * zk
        if inner > 0.0:
            return max(0.0, min(re2, a - math.sqrt(inner)))
    term = rg * rg - (a - re2) ** 2
    z_int = math.sqrt(term) if term > 1e-9 else 0.0
    if z_arc_end < z_int - 1e-4:
        inner_edge = max(0.0, rg * rg - z_arc_end * z_arc_end)
        return max(0.0, min(re2, a - math.sqrt(inner_edge)))
    return re2



def _build_geom(params: dict, scale: float = 0.1) -> dict:
    """Convert worm_math dimensions to Fusion modeling constants in cm."""
    m = params["module_m"] * scale
    q = params["diameter_factor_q"]
    a = params["center_distance_a"] * scale
    direction = params.get("direction", "Right")
    px = params["axial_pitch_px"] * scale
    jx = params.get("axial_backlash_jx", 0.0) * scale

    return {
        "m": m,
        "z1": params["starts_z1"],
        "z2": params["teeth_z2"],
        "a": a,
        "r1": (m * q) / 2.0,
        "r2": (m * params["teeth_z2"]) / 2.0,
        "ra0": params["hob_tip_diameter_da0"] * scale / 2.0,
        "rf1": params["worm_root_diameter_df1"] * scale / 2.0,
        "ra2": params["wheel_throat_diameter_da2"] * scale / 2.0,
        "re2": params["wheel_tip_diameter_de2"] * scale / 2.0,
        "rg": params["wheel_throat_radius_rg2"] * scale,
        "b2": params["wheel_face_width_b2"] * scale,
        "tan_a": math.tan(math.radians(params["pressure_angle_axial_deg"])),
        "sx": (px / 2.0) + (jx / 2.0),
        "lead": params["lead_pz"] * scale,
        "lead_sign": 1.0 if direction == "Right" else -1.0,
    }


def _solve_flank_point(zk: float, R: float, right: bool, geom: dict) -> float:
    """Solve for one tooth profile point and return its polar angle theta in radians.

    For each candidate theta, maximize the cutter clearance function over the valid generating angle range.
    max_g < 0 indicates cut material and max_g >= 0 indicates retained wheel material.
    The negative-to-positive crossing is the theoretical conjugate flank.

    Search method:
      * Use the entire ±60° interval to enclose the root.
      * Scan to find a bracket, then bisect to avoid clipping to an endpoint
        when the original bracket misses the root and yields a degenerate profile.
      * Raise an error if the material boundary cannot be found.
    """
    a = geom["a"]
    r1 = geom["r1"]
    r2 = geom["r2"]
    rf1 = geom["rf1"]
    ra0 = geom["ra0"]
    tan_a = geom["tan_a"]
    sx = geom["sx"]
    lead = geom["lead"]
    lead_sign = geom["lead_sign"]
    zk2 = zk * zk
    r_root_exact = geom["r_root_exact"]

    ratio = min(1.0, r_root_exact / R)
    d_phi_max = math.acos(ratio)
    if d_phi_max <= 1e-9:
        raise RuntimeError(
            "Could not solve the flank: degenerate generating interval at zk={:.4f} mm and R={:.4f} mm. "
            "The starting root radius must exceed the throat radius at this section.".format(zk * 10.0, R * 10.0)
        )

    def gap(th, pv):
        """Use positive clearance on the retained material side.

        The cutter tooth-space extends axially from axial - w_r to axial + w_r in the worm frame.
          - Right flank retains material where Y_w >= axial - w_r.
          - Left flank retains material where Y_w <= axial + w_r.
        Use s = +1 or -1 so both flanks share the root-search code.
        """
        s = 1.0 if right else -1.0
        ang = th + pv
        X_w = R * math.cos(ang)
        Y_w = R * math.sin(ang)
        r_w = math.sqrt((a - X_w) ** 2 + zk2)
        r_c = max(rf1, min(ra0, r_w))
        w_r = (sx / 2.0) - (r_c - r1) * tan_a
        sin_p = max(-0.999, min(0.999, zk / r_c))
        axial = r2 * pv + lead_sign * lead * math.asin(sin_p) / (2.0 * math.pi)
        return s * (Y_w - axial) + w_r

    # The flank is the retained material boundary. The gap sign differs by side:
    #   Right flank: Y_w >= axial - w_r corresponds to gap <= 0.
    #   Left flank: Y_w <= axial + w_r corresponds to gap >= 0.
    # As theta increases, both flanks go from retained material to removed material.
    # Only the inside(mg) predicate differs.
    if right:
        def inside(mg):
            return mg <= 0.0
    else:
        def inside(mg):
            return mg >= 0.0

    def max_g(th):
        """Maximum clearance over the valid generating angle range at this polar angle."""
        p_lo = -th - d_phi_max
        p_hi = -th + d_phi_max
        if p_lo >= p_hi:
            return -1.0
        c_p = p_hi - _GOLDEN * (p_hi - p_lo)
        d_p = p_lo + _GOLDEN * (p_hi - p_lo)
        f_c = gap(th, c_p)
        f_d = gap(th, d_p)
        for _ in range(24):
            if f_c > f_d:
                p_hi = d_p
                d_p = c_p
                f_d = f_c
                c_p = p_hi - _GOLDEN * (p_hi - p_lo)
                f_c = gap(th, c_p)
            else:
                p_lo = c_p
                c_p = d_p
                f_c = f_d
                d_p = p_lo + _GOLDEN * (p_hi - p_lo)
                f_d = gap(th, d_p)
        return gap(th, 0.5 * (p_lo + p_hi))

    # ---- Scan for the first interval where max_g crosses the material boundary ----
    span = 2.0 * _GEN_LIMIT
    n_steps = max(1, int(span / _GEN_SCAN_STEP))

    t_prev = -_GEN_LIMIT
    f_prev = max_g(t_prev)
    bracket = None
    for k in range(1, n_steps + 1):
        t = -_GEN_LIMIT + span * k / float(n_steps)
        f_t = max_g(t)
        if inside(f_prev) and not inside(f_t):
            bracket = (t_prev, t)
            break
        t_prev = t
        f_prev = f_t

    if bracket is None:
        raise RuntimeError(
            "Could not solve the flank at zk={:.4f} mm, R={:.4f} mm ({} flank) within ±{:.0f}°. "
            "The solver found no material boundary for this combination. "
            "Check the module, diameter factor, profile shift, and face width b2.".format(
                zk * 10.0, R * 10.0, "right" if right else "left", math.degrees(_GEN_LIMIT)
            )
        )

    # ---- Bisect with retained material at lo and cut material at hi ----
    lo, hi = bracket
    for _ in range(48):
        mid = 0.5 * (lo + hi)
        if inside(max_g(mid)):
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def _compute_section_curves(params: dict, K: int = 7) -> list:
    """
    Solve theoretical conjugate flank points for one tooth space on K sections.

    Return a list of sections with:
      - 'zk': section coordinate along world Z (cm)
      - 'pts_right': right flank (X, Y) points in cm from root to tip
      - 'pts_left': left flank (X, Y) points in cm from root to tip
    """
    geom = _build_geom(params)
    a = geom["a"]
    m = geom["m"]
    rg = geom["rg"]
    re2 = geom["re2"]
    ra2 = geom["ra2"]
    ra0 = geom["ra0"]
    b2 = geom["b2"]

    if K < 3:
        raise RuntimeError("At least 3 sections are required for a solid loft.")

    # Cover 105% of the face width along Z so the cutter passes both end faces.
    z_max = (b2 / 2.0) * 1.05
    # Use the same throat arc end as the revolved blank to align the profile.
    z_arc_end = _throat_arc_end(a, rg, re2, b2)
    sections_data = []

    for idx in range(K):
        zk = -z_max + 2.0 * z_max * idx / float(K - 1)
        zk2 = zk * zk

        # End the solved tooth flank at the actual blank radius for this section.
        # Solving farther out introduces irrelevant straight edges and distortion.
        r_blank = _blank_outer_radius(a, rg, re2, zk, z_arc_end)
        r_flank_top = min(re2, max(ra2, r_blank))
        # Place the cutter top about 0.6*m above the largest blank radius re2,
        # so the end sections cut through the outside cylinder without leaving thin fins.
        r_cut_top = re2 + 0.6 * m

        # Actual throat root radius at section zk.
        r_root_exact = a - math.sqrt(max(0.1, ra0 ** 2 - zk2))
        geom["r_root_exact"] = r_root_exact
        # Offset 0.01*m from the theoretical root radius to avoid a degenerate endpoint.
        r_start = r_root_exact + 0.01 * m

        if r_flank_top <= r_start + 1e-9:
            raise RuntimeError(
                "Face width b2 is too large or the module is too small. At zk={:.4f} mm, the blank radius "
                "{:.4f} mm is at or below the starting root radius {:.4f} mm. "
                "Reduce b2 or increase the module m.".format(zk * 10.0, r_blank * 10.0, r_start * 10.0)
            )

        pts_right = []
        pts_left = []

        for i_R in range(_N_FLANK):
            R = r_start + (r_flank_top - r_start) * i_R / float(_N_FLANK - 1)
            th_R = _solve_flank_point(zk, R, True, geom)
            th_L = _solve_flank_point(zk, R, False, geom)
            pts_right.append((R * math.cos(th_R), R * math.sin(th_R)))
            pts_left.append((R * math.cos(th_L), R * math.sin(th_L)))

        # Extend the terminal flank direction above the largest blank radius to close the cutter.
        # Extend past re2 even for sections whose throat radius is smaller,
        # so the outside cylinder is cut completely.
        th_R_top = math.atan2(pts_right[-1][1], pts_right[-1][0])
        th_L_top = math.atan2(pts_left[-1][1], pts_left[-1][0])
        pts_right.append((r_cut_top * math.cos(th_R_top), r_cut_top * math.sin(th_R_top)))
        pts_left.append((r_cut_top * math.cos(th_L_top), r_cut_top * math.sin(th_L_top)))

        sections_data.append({
            "zk": zk,
            "pts_right": pts_right,
            "pts_left": pts_left,
        })

    return sections_data


def build_worm_wheel(
    component: adsk.fusion.Component,
    params: dict,
    quality: str = "standard"
) -> adsk.fusion.BRepBody:
    """
    Build a solid worm wheel without a bore so it can be bored or keyed later.

    :param component: target Fusion Component
    :param params: dictionary returned by worm_math.to_dict()
    :param quality: loft quality (fast: 5, standard: 7, fine: 9, ultra: 11 sections)
    :return: generated wheel BRepBody
    """
    scale = 0.1  # Convert mm to cm.

    geom = _build_geom(params)
    a = geom["a"]
    b2 = geom["b2"]
    re2 = geom["re2"]
    da2 = geom["ra2"] * 2.0
    rg = geom["rg"]

    features = component.features
    sketches = component.sketches

    # =========================================================================
    # 1. Revolve a solid wheel blank.
    # Draw the outline on XZ and revolve it 360 degrees about the centerline.
    # =========================================================================
    blank_sketch = sketches.add(component.xZConstructionPlane)
    lines = blank_sketch.sketchCurves.sketchLines
    arcs = blank_sketch.sketchCurves.sketchArcs

    # Generating throat radius rg = a - da2 / 2.
    # _compute_section_curves shares the helper for z_arc_end.
    # This keeps the loft boundary aligned with the revolved blank after changes.
    z_int_term = rg * rg - (a - re2) ** 2
    z_int = math.sqrt(z_int_term) if z_int_term > 1e-9 else 0.0
    z_arc_end = _throat_arc_end(a, rg, re2, b2)
    is_narrow = (b2 / 2.0) <= z_int + 1e-4
    x_arc_end = a - math.sqrt(max(1e-6, rg ** 2 - z_arc_end ** 2))

    # Wheel end chamfer, defaulting to 5% of b2 per side.
    wheel_chamfer_c = params.get(
        "wheel_chamfer_c", 0.05 * params["wheel_face_width_b2"]
    ) * scale

    p_center_top_m = adsk.core.Point3D.create(0.0, 0.0, b2 / 2.0)
    p_center_low_m = adsk.core.Point3D.create(0.0, 0.0, -b2 / 2.0)

    if is_narrow:
        # Narrow wheel: the throat arc continues across the face width with no re2 cylinder.
        c_eff = min(wheel_chamfer_c, (b2 / 2.0) * 0.45, (x_arc_end - da2 / 2.0) * 0.45) if wheel_chamfer_c > 1e-4 else 0.0
        has_chamfer = (c_eff > 1e-4)

        if has_chamfer:
            z_ch_arc = (b2 / 2.0) - c_eff
            x_ch_arc = a - math.sqrt(max(1e-6, rg ** 2 - z_ch_arc ** 2))
            p_arc_low_m = adsk.core.Point3D.create(x_ch_arc, 0.0, -z_ch_arc)
            p_arc_mid_m = adsk.core.Point3D.create(da2 / 2.0, 0.0, 0.0)
            p_arc_top_m = adsk.core.Point3D.create(x_ch_arc, 0.0, z_ch_arc)

            p_ch_face_top_m = adsk.core.Point3D.create(x_arc_end - c_eff, 0.0, b2 / 2.0)
            p_ch_face_low_m = adsk.core.Point3D.create(x_arc_end - c_eff, 0.0, -b2 / 2.0)
        else:
            p_arc_low_m = adsk.core.Point3D.create(x_arc_end, 0.0, -b2 / 2.0)
            p_arc_mid_m = adsk.core.Point3D.create(da2 / 2.0, 0.0, 0.0)
            p_arc_top_m = adsk.core.Point3D.create(x_arc_end, 0.0, b2 / 2.0)
    else:
        # Wide wheel: the throat arc joins the re2 cylinder at z_int.
        dz_rim = (b2 / 2.0) - z_arc_end
        c_eff = min(wheel_chamfer_c, dz_rim * 0.95, (b2 / 2.0) * 0.45) if dz_rim > 1e-4 else 0.0
        has_chamfer = (c_eff > 1e-4)

        p_arc_low_m = adsk.core.Point3D.create(re2, 0.0, -z_arc_end)
        p_arc_mid_m = adsk.core.Point3D.create(da2 / 2.0, 0.0, 0.0)
        p_arc_top_m = adsk.core.Point3D.create(re2, 0.0, z_arc_end)

        if has_chamfer:
            p_ch_rim_top_m = adsk.core.Point3D.create(re2, 0.0, (b2 / 2.0) - c_eff)
            p_ch_face_top_m = adsk.core.Point3D.create(re2 - c_eff, 0.0, b2 / 2.0)
            p_ch_face_low_m = adsk.core.Point3D.create(re2 - c_eff, 0.0, -b2 / 2.0)
            p_ch_rim_low_m = adsk.core.Point3D.create(re2, 0.0, -(b2 / 2.0) + c_eff)
        else:
            p_rim_top_m = adsk.core.Point3D.create(re2, 0.0, b2 / 2.0)
            p_rim_low_m = adsk.core.Point3D.create(re2, 0.0, -b2 / 2.0)

    # Convert to sketch-local 2D coordinates.
    s_arc_low = blank_sketch.modelToSketchSpace(p_arc_low_m)
    s_arc_mid = blank_sketch.modelToSketchSpace(p_arc_mid_m)
    s_arc_top = blank_sketch.modelToSketchSpace(p_arc_top_m)
    s_center_top = blank_sketch.modelToSketchSpace(p_center_top_m)
    s_center_low = blank_sketch.modelToSketchSpace(p_center_low_m)

    # Draw the throat arc.
    throat_arc = arcs.addByThreePoints(s_arc_low, s_arc_mid, s_arc_top)
    curr_pt = throat_arc.endSketchPoint

    if is_narrow:
        if has_chamfer:
            s_ch_face_top = blank_sketch.modelToSketchSpace(p_ch_face_top_m)
            s_ch_face_low = blank_sketch.modelToSketchSpace(p_ch_face_low_m)

            # 1. Top chamfer.
            l_chamfer_top = lines.addByTwoPoints(curr_pt, s_ch_face_top)
            curr_pt = l_chamfer_top.endSketchPoint
            # 2. Top end face.
            l_top = lines.addByTwoPoints(curr_pt, s_center_top)
            curr_pt = l_top.endSketchPoint
            # 3. Revolve axis.
            center_line = lines.addByTwoPoints(l_top.endSketchPoint, s_center_low)
            curr_pt = center_line.endSketchPoint
            # 4. Bottom end face.
            l_bot = lines.addByTwoPoints(curr_pt, s_ch_face_low)
            curr_pt = l_bot.endSketchPoint
            # 5. Bottom chamfer closes to the throat arc.
            lines.addByTwoPoints(curr_pt, throat_arc.startSketchPoint)
        else:
            # 1. Top end face.
            l_top = lines.addByTwoPoints(curr_pt, s_center_top)
            curr_pt = l_top.endSketchPoint
            # 2. Revolve axis.
            center_line = lines.addByTwoPoints(l_top.endSketchPoint, s_center_low)
            curr_pt = center_line.endSketchPoint
            # 3. Bottom end face closes to the throat arc.
            lines.addByTwoPoints(curr_pt, throat_arc.startSketchPoint)
    else:
        if has_chamfer:
            s_ch_rim_top = blank_sketch.modelToSketchSpace(p_ch_rim_top_m)
            s_ch_face_top = blank_sketch.modelToSketchSpace(p_ch_face_top_m)
            s_ch_face_low = blank_sketch.modelToSketchSpace(p_ch_face_low_m)
            s_ch_rim_low = blank_sketch.modelToSketchSpace(p_ch_rim_low_m)

            # 1. Top outside cylinder.
            if p_arc_top_m.distanceTo(p_ch_rim_top_m) > 1e-4:
                l_rim = lines.addByTwoPoints(curr_pt, s_ch_rim_top)
                curr_pt = l_rim.endSketchPoint
            # 2. Top chamfer.
            l_chamfer_top = lines.addByTwoPoints(curr_pt, s_ch_face_top)
            curr_pt = l_chamfer_top.endSketchPoint
            # 3. Top end face.
            l_top = lines.addByTwoPoints(curr_pt, s_center_top)
            curr_pt = l_top.endSketchPoint
            # 4. Revolve axis.
            center_line = lines.addByTwoPoints(l_top.endSketchPoint, s_center_low)
            curr_pt = center_line.endSketchPoint
            # 5. Bottom end face.
            l_bot = lines.addByTwoPoints(curr_pt, s_ch_face_low)
            curr_pt = l_bot.endSketchPoint
            # 6. Bottom chamfer.
            l_chamfer_bot = lines.addByTwoPoints(curr_pt, s_ch_rim_low)
            curr_pt = l_chamfer_bot.endSketchPoint
            # 7. Bottom outside cylinder closes to the throat arc.
            lines.addByTwoPoints(curr_pt, throat_arc.startSketchPoint)
        else:
            s_rim_top = blank_sketch.modelToSketchSpace(p_rim_top_m)
            s_rim_low = blank_sketch.modelToSketchSpace(p_rim_low_m)
            if p_arc_top_m.distanceTo(p_rim_top_m) > 1e-4:
                l1 = lines.addByTwoPoints(curr_pt, s_rim_top)
                curr_pt = l1.endSketchPoint
            l2 = lines.addByTwoPoints(curr_pt, s_center_top)
            center_line = lines.addByTwoPoints(l2.endSketchPoint, s_center_low)
            curr_pt = center_line.endSketchPoint
            if p_arc_low_m.distanceTo(p_rim_low_m) > 1e-4:
                l4 = lines.addByTwoPoints(curr_pt, s_rim_low)
                curr_pt = l4.endSketchPoint
            lines.addByTwoPoints(curr_pt, throat_arc.startSketchPoint)

    if blank_sketch.profiles.count == 0:
        raise RuntimeError("The wheel blank sketch did not form a closed profile.")

    # Revolve the largest closed profile and ignore slivers adjacent to the axis.
    max_prof = None
    max_area = -1.0
    for prof in blank_sketch.profiles:
        try:
            area = prof.areaProperties().area
            if area > max_area:
                max_area = area
                max_prof = prof
        except Exception:
            pass

    if max_prof is None:
        max_prof = blank_sketch.profiles.item(0)

    revolves = features.revolveFeatures
    rev_input = revolves.createInput(
        max_prof, center_line, adsk.fusion.FeatureOperations.NewBodyFeatureOperation
    )
    rev_input.setAngleExtent(False, adsk.core.ValueInput.createByString("360 deg"))
    blank_feat = revolves.add(rev_input)

    wheel_body = blank_feat.bodies.item(0)
    wheel_body.name = "WormWheel"

    # =========================================================================
    # 2. Loft conjugate sections to create one tooth-space cutter.
    # Sketch the sections on parallel planes, then loft the profiles into one solid.
    # =========================================================================
    if quality == "ultra":
        K_sections = 11
    elif quality == "fine":
        K_sections = 9
    elif quality == "fast":
        K_sections = 5
    else:
        K_sections = 7

    sections_data = _compute_section_curves(params, K=K_sections)
    if len(sections_data) < 3:
        raise RuntimeError("Could not calculate enough valid conjugate sections for one tooth space.")

    # Create section sketches and the loft in a temporary component to keep the main timeline clean.
    #
    # Part designs disallow child components, so addNewComponent may fail.
    # In that case, loft in the active component
    # and remove the temporary loft body and sketches after use.
    temp_mgr = adsk.fusion.TemporaryBRepManager.get()
    slot_ref = None

    temp_occ = None
    temp_comp = component
    owns_temp = False
    try:
        temp_occ = component.occurrences.addNewComponent(adsk.core.Matrix3D.create())
        temp_comp = temp_occ.component
        owns_temp = True
    except Exception:
        # For Part designs, loft directly in the current component.
        temp_occ = None
        temp_comp = component
        owns_temp = False

    # In the fallback path, clean up the loft body directly since there is no temporary component.
    bodies_before = set()
    if not owns_temp:
        try:
            for b in component.bRepBodies:
                bodies_before.add(b.entityToken)
        except Exception:
            bodies_before = None

    try:
        temp_planes = temp_comp.constructionPlanes
        temp_sketches = temp_comp.sketches
        loft_feats = temp_comp.features.loftFeatures
        loft_input = loft_feats.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)

        for s in sections_data:
            plane_input = temp_planes.createInput()
            offset_val = adsk.core.ValueInput.createByReal(s["zk"])
            plane_input.setByOffset(temp_comp.xYConstructionPlane, offset_val)
            c_plane = temp_planes.add(plane_input)

            sk = temp_sketches.add(c_plane)
            sk_lines = sk.sketchCurves.sketchLines
            sk_splines = sk.sketchCurves.sketchFittedSplines

            # Coalesce nearly coincident points.
            def _clean(pts):
                out = [pts[0]]
                for pt in pts[1:]:
                    if math.hypot(pt[0] - out[-1][0], pt[1] - out[-1][1]) > 1e-4:
                        out.append(pt)
                return out

            clean_r = _clean(s["pts_right"])
            clean_l = _clean(s["pts_left"])
            if len(clean_r) < 2 or len(clean_l) < 2:
                raise RuntimeError(
                    "Not enough profile points to loft the tooth-space section at zk={:.4f} mm.".format(s["zk"] * 10.0)
                )

            def _add_curve(sk_obj, clean_pts, splines, ln_coll):
                coll = adsk.core.ObjectCollection.create()
                for pt in clean_pts:
                    coll.add(adsk.core.Point3D.create(pt[0], pt[1], 0.0))
                try:
                    spline = splines.add(coll)
                    return spline.startSketchPoint, spline.endSketchPoint
                except Exception:
                    # Use a polyline if the spline degenerates.
                    prev_p = None
                    start_p = None
                    for pt in clean_pts:
                        sp = sk_obj.sketchPoints.add(adsk.core.Point3D.create(pt[0], pt[1], 0.0))
                        if prev_p is None:
                            start_p = sp
                        else:
                            ln_coll.addByTwoPoints(prev_p, sp)
                        prev_p = sp
                    return start_p, prev_p

            start_r, end_r = _add_curve(sk, clean_r, sk_splines, sk_lines)
            start_l, end_l = _add_curve(sk, clean_l, sk_splines, sk_lines)

            # Close the tooth tip and root boundaries.
            sk_lines.addByTwoPoints(end_r, end_l)
            sk_lines.addByTwoPoints(start_l, start_r)

            if sk.profiles.count == 0:
                raise RuntimeError(
                    "The tooth-space sketch at zk={:.4f} mm did not form a closed profile.".format(s["zk"] * 10.0)
                )

            best_prof = None
            max_a = -1.0
            for p in sk.profiles:
                try:
                    pa = p.areaProperties().area
                    if pa > max_a:
                        max_a = pa
                        best_prof = p
                except Exception:
                    pass
            if best_prof is None:
                best_prof = sk.profiles.item(0)

            loft_input.loftSections.add(best_prof)

        if loft_input.loftSections.count < 3:
            raise RuntimeError("Insufficient section profiles to loft a valid tooth-space cutter.")

        loft_input.isSolid = True
        try:
            loft_input.isTangentEdgesMerged = True
        except Exception:
            pass
        loft_feat = loft_feats.add(loft_input)
        if loft_feat.bodies.count == 0:
            raise RuntimeError("The tooth-space loft produced no solid bodies.")
        slot_body = loft_feat.bodies.item(0)
        slot_ref = temp_mgr.copy(slot_body)
    finally:
        if owns_temp and temp_occ is not None:
            # Normally, deleting the temporary component also removes the sketches and loft.
            try:
                temp_occ.deleteMe()
            except Exception:
                pass
        else:
            # In the fallback path, delete only the loft body in the target component.
            try:
                remove_feats_local = component.features.removeFeatures
                for b in list(component.bRepBodies):
                    if bodies_before is None:
                        continue
                    try:
                        if b.entityToken not in bodies_before:
                            remove_feats_local.add(b)
                    except Exception:
                        pass
            except Exception:
                pass
            # Hide sketches and construction planes from the fallback path.
            for sk in component.sketches:
                try:
                    sk.isLightBulbOn = False
                except Exception:
                    pass
            for pl in component.constructionPlanes:
                try:
                    pl.isLightBulbOn = False
                except Exception:
                    pass

    if slot_ref is None or slot_ref.volume <= 1e-5:
        raise RuntimeError("The tooth-space loft did not produce valid 3D geometry.")

    # =========================================================================
    # 3. Subtract z2 circularly patterned tooth-space cutters.
    # =========================================================================
    blank_copy = temp_mgr.copy(wheel_body)
    v_init = blank_copy.volume

    n_failed = 0
    for k in range(geom["z2"]):
        angle_k = k * (2.0 * math.pi / float(geom["z2"]))
        mat_k = adsk.core.Matrix3D.create()
        mat_k.setToRotation(
            angle_k,
            adsk.core.Vector3D.create(0.0, 0.0, 1.0),
            adsk.core.Point3D.create(0.0, 0.0, 0.0)
        )
        slot_k = temp_mgr.copy(slot_ref)
        temp_mgr.transform(slot_k, mat_k)
        try:
            temp_mgr.booleanOperation(
                blank_copy, slot_k, adsk.fusion.BooleanTypes.DifferenceBooleanType
            )
        except Exception:
            n_failed += 1

    v_final = blank_copy.volume
    cut_vol = v_init - v_final
    if cut_vol <= 1e-4:
        raise RuntimeError(
            "The wheel cuts did not remove material (initial: {:.3f} cm³, final: {:.3f} cm³, "
            "Boolean failures: {} of {}).".format(v_init, v_final, n_failed, geom["z2"])
        )
    if n_failed > 0:
        raise RuntimeError(
            "{} of {} tooth-space Boolean cuts failed. Generation stopped because the wheel was incomplete. "
            "Reduce z2, increase the module, or use a lower loft quality and retry.".format(n_failed, geom["z2"])
        )

    # =========================================================================
    # 4. Insert the finished wheel solid into the design and remove the blank.
    # =========================================================================
    remove_feats = features.removeFeatures

    design = adsk.fusion.Design.cast(component.parentDesign)
    final_body = None

    if design and design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
        # In parametric mode, insert the external BRep through a BaseFeature, then remove the blank.
        base_feat = None
        try:
            base_feat = features.baseFeatures.add()
            base_feat.startEdit()
            try:
                component.bRepBodies.add(blank_copy, base_feat)
            finally:
                base_feat.finishEdit()
        except Exception:
            # If insertion fails, try the direct modeling path to avoid returning an empty result.
            if base_feat is not None:
                try:
                    base_feat.deleteMe()
                except Exception:
                    pass
            final_body = component.bRepBodies.add(blank_copy)
        else:
            if base_feat.bodies.count == 0:
                raise RuntimeError("Could not insert the wheel solid. The BaseFeature produced no bodies.")
            max_vol = -1.0
            main_body = None
            for b in base_feat.bodies:
                try:
                    if b.volume > max_vol:
                        max_vol = b.volume
                        main_body = b
                except Exception:
                    pass
            if main_body is None:
                main_body = base_feat.bodies.item(0)
            for b in base_feat.bodies:
                if b != main_body:
                    try:
                        features.removeFeatures.add(b)
                    except Exception:
                        try:
                            b.isVisible = False
                        except Exception:
                            pass
            final_body = main_body
    else:
        final_body = component.bRepBodies.add(blank_copy)

    if final_body is None:
        raise RuntimeError("Could not insert the finished wheel solid into the design.")

    # Remove the original blank.
    try:
        remove_feats.add(wheel_body)
    except Exception:
        try:
            wheel_body.isVisible = False
        except Exception:
            pass

    # Hide the blank sketch and construction planes.
    for sk in component.sketches:
        try:
            sk.isLightBulbOn = False
        except Exception:
            pass
    for pl in component.constructionPlanes:
        try:
            pl.isLightBulbOn = False
        except Exception:
            pass

    final_body.name = "WormWheel"
    return final_body
