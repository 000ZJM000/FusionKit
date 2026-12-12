"""
worm_builder.py - Build a worm solid in Fusion.

Sweep a normal-section cutter along a fitted 3D pitch helix with an outside guide rail.
The guide preserves the ZA or ZN cutter orientation and reduces distortion at the ends.

Build a cylindrical worm of length b1 without shaft extensions.
The model uses the sweep workflow throughout.
"""

import math
import adsk.core
import adsk.fusion


def build_worm(
    component: adsk.fusion.Component,
    params: dict,
) -> adsk.fusion.BRepBody:
    """
    Build a worm solid of length b1 without shaft extensions in the given component.

    :param component: target Fusion Component
    :param params: dictionary from worm_math.to_dict()
    :return: generated BRepBody
    """
    scale = 0.1  # Convert mm to Fusion internal cm.

    m = params["module_m"] * scale
    z1 = params["starts_z1"]
    direction = params.get("direction", "Right")

    # Read dimensions.
    r0 = (params["worm_pitch_diameter_d1"] / 2.0) * scale
    ra = (params["worm_tip_diameter_da1"] / 2.0) * scale
    hf1 = params["dedendum_hf1"] * scale

    b1 = params["worm_length_b1"] * scale
    if b1 <= 0.0:
        raise RuntimeError(
            "Worm thread length b1 = {:.3f} mm must be positive.".format(params["worm_length_b1"])
        )

    px = params["axial_pitch_px"] * scale
    pz = params["lead_pz"] * scale
    alpha_n = math.radians(params["pressure_angle_normal_deg"])
    en = params["worm_normal_space_en"] * scale
    backlash_jn = params.get("normal_backlash_jn", 0.0) * scale
    # Assign half the normal backlash to the worm by widening the cutter, reducing tooth thickness by jn / 2.
    en_eff = en + (backlash_jn / 2.0)

    features = component.features
    sketches = component.sketches

    # =========================================================================
    # 1. Make the cylindrical blank.
    # Extrude the blank symmetrically to the exact length b1, from -b1/2 to +b1/2.
    # The extrusion sets both end faces.
    #
    # The old workflow extruded to b1 + 2*pz and used two SplitBody planes.
    # Deleting cut segments could invalidate the body proxy
    # and cause BODY_REFERENCE_LOST on the second split. The sweep path already
    # extends beyond each end by 1.0*pz, letting the cutter enter and exit
    # completely while the blank stays at its final length.
    # =========================================================================
    ext_margin = 1.0 * pz          # Overrun used only for cutter entry and exit on the helix path.
    total_stock = b1

    if total_stock <= 0.0:
        raise RuntimeError(
            "Worm thread length b1 = {:.3f} mm must be positive.".format(b1 * 10.0)
        )

    extrudes = features.extrudeFeatures
    blank_sketch = sketches.add(component.xYConstructionPlane)
    blank_sketch.sketchCurves.sketchCircles.addByCenterRadius(
        adsk.core.Point3D.create(0, 0, 0), ra
    )
    blank_prof = blank_sketch.profiles.item(0)
    ext = extrudes.createInput(blank_prof, adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    ext.setSymmetricExtent(adsk.core.ValueInput.createByReal(total_stock / 2.0), False)
    blank_feat = extrudes.add(ext)
    worm_body = blank_feat.bodies.item(0)
    worm_body.name = "Worm"

    # =========================================================================
    # 2. Generate the 3D pitch helix and outside guide rail.
    # The two helices constrain the cutter frame against twist along the path.
    # Keeping its radial orientation prevents sweep self-intersection (ASM_SELF_INTER).
    # Extend both ends beyond the blank by ext_margin + 0.2*pz for full cutter travel.
    # =========================================================================
    z_start = -(b1 / 2.0 + ext_margin + 0.2 * pz)
    z_end = +(b1 / 2.0 + ext_margin + 0.2 * pz)
    total_length_z = z_end - z_start
    total_turns = total_length_z / pz

    pts_per_turn = 36
    num_points = max(24, int(total_turns * pts_per_turn)) + 1

    is_rh = (direction == "Right")
    y_sign = 1.0 if is_rh else -1.0

    path_points = adsk.core.ObjectCollection.create()
    rail_points = adsk.core.ObjectCollection.create()

    for i in range(num_points):
        th = (z_start / pz) * 2.0 * math.pi + i * (total_turns * 2.0 * math.pi) / (num_points - 1)
        z = (pz / (2.0 * math.pi)) * th
        cos_th = math.cos(th)
        sin_th = y_sign * math.sin(th)
        path_points.add(adsk.core.Point3D.create(r0 * cos_th, r0 * sin_th, z))
        rail_points.add(adsk.core.Point3D.create(ra * cos_th, ra * sin_th, z))

    path_sketch = sketches.add(component.xYConstructionPlane)
    path_sketch.is3D = True
    path_spline = path_sketch.sketchCurves.sketchFittedSplines.add(path_points)
    helix_path = features.createPath(path_spline)

    rail_spline = path_sketch.sketchCurves.sketchFittedSplines.add(rail_points)
    rail_path = features.createPath(rail_spline)

    # =========================================================================
    # 3. Build the normal plane at the start of the helix.
    # =========================================================================
    planes = component.constructionPlanes
    plane_input = planes.createInput()
    plane_input.setByDistanceOnPath(helix_path, adsk.core.ValueInput.createByReal(0.0))
    norm_plane = planes.add(plane_input)
    norm_plane.isLightBulbOn = False

    # =========================================================================
    # 4. Sketch the trapezoid cutter on the analytic normal-section frame.
    # Take the cross product of the tangent and radial vectors to get the binormal without projection error.
    # =========================================================================
    th0 = (z_start / pz) * 2.0 * math.pi
    p0 = adsk.core.Point3D.create(r0 * math.cos(th0), y_sign * r0 * math.sin(th0), z_start)

    # Outward radial unit vector ur.
    ur = [math.cos(th0), y_sign * math.sin(th0), 0.0]

    # Tangent T = (-r0 * sin(th0), y_sign * r0 * cos(th0), pz / (2*pi)).
    c_pitch = pz / (2.0 * math.pi)
    # Binormal ut = (T x ur) / ||T x ur||.
    ut_raw = [-c_pitch * y_sign * math.sin(th0), c_pitch * math.cos(th0), -y_sign * r0]
    ut_len = math.sqrt(ut_raw[0] ** 2 + ut_raw[1] ** 2 + ut_raw[2] ** 2)
    ut = [ut_raw[0] / ut_len, ut_raw[1] / ut_len, ut_raw[2] / ut_len]

    delta_top = ra - r0
    w_top = en_eff / 2.0 + delta_top * math.tan(alpha_n)

    # Use -hf1 for the root depth. hf1 already includes the standard 0.2m clearance.
    delta_bot = -hf1
    w_bot = max(0.05 * m, en_eff / 2.0 + delta_bot * math.tan(alpha_n))

    # Calculate four coplanar trapezoid vertices in model space.
    v1 = adsk.core.Point3D.create(p0.x + delta_top * ur[0] + w_top * ut[0], p0.y + delta_top * ur[1] + w_top * ut[1], p0.z + delta_top * ur[2] + w_top * ut[2])
    v2 = adsk.core.Point3D.create(p0.x + delta_top * ur[0] - w_top * ut[0], p0.y + delta_top * ur[1] - w_top * ut[1], p0.z + delta_top * ur[2] - w_top * ut[2])
    v3 = adsk.core.Point3D.create(p0.x + delta_bot * ur[0] - w_bot * ut[0], p0.y + delta_bot * ur[1] - w_bot * ut[1], p0.z + delta_bot * ur[2] - w_bot * ut[2])
    v4 = adsk.core.Point3D.create(p0.x + delta_bot * ur[0] + w_bot * ut[0], p0.y + delta_bot * ur[1] + w_bot * ut[1], p0.z + delta_bot * ur[2] + w_bot * ut[2])

    cutter_sketch = sketches.add(norm_plane)
    p1_2d = cutter_sketch.modelToSketchSpace(v1)
    p2_2d = cutter_sketch.modelToSketchSpace(v2)
    p3_2d = cutter_sketch.modelToSketchSpace(v3)
    p4_2d = cutter_sketch.modelToSketchSpace(v4)

    c_lines = cutter_sketch.sketchCurves.sketchLines
    l1 = c_lines.addByTwoPoints(p1_2d, p2_2d)
    l2 = c_lines.addByTwoPoints(l1.endSketchPoint, p3_2d)
    l3 = c_lines.addByTwoPoints(l2.endSketchPoint, p4_2d)
    c_lines.addByTwoPoints(l3.endSketchPoint, l1.startSketchPoint)

    if cutter_sketch.profiles.count == 0:
        raise RuntimeError("The tooth-space cutter sketch did not form a valid closed profile.")
    cutter_prof = cutter_sketch.profiles.item(0)

    # =========================================================================
    # 5. Sweep-cut with the path and guide rail without scaling.
    # The outside guide rail fixes orientation. ProfileNoScalingOption preserves the cutter dimensions.
    # =========================================================================
    sweeps = features.sweepFeatures
    sweep_input = sweeps.createInput(
        cutter_prof, helix_path, adsk.fusion.FeatureOperations.CutFeatureOperation
    )
    try:
        sweep_input.guideRail = rail_path
        sweep_input.profileScaling = adsk.fusion.SweepProfileScalingOptions.SweepProfileNoScalingOption
    except Exception:
        sweep_input.orientation = adsk.fusion.SweepOrientationTypes.PerpendicularOrientationType

    try:
        sweep_input.participantBodies = [worm_body]
    except Exception:
        pass

    try:
        sweep_feat = sweeps.add(sweep_input)
    except Exception as e_sweep:
        # Fall back to a perpendicular sweep if the Fusion version limits guide rails.
        sweep_input_retry = sweeps.createInput(
            cutter_prof, helix_path, adsk.fusion.FeatureOperations.CutFeatureOperation
        )
        sweep_input_retry.orientation = adsk.fusion.SweepOrientationTypes.PerpendicularOrientationType
        try:
            sweep_input_retry.participantBodies = [worm_body]
        except Exception:
            pass
        try:
            sweep_feat = sweeps.add(sweep_input_retry)
        except Exception as e_retry:
            raise RuntimeError(f"Worm sweep cut failed: {e_sweep} (perpendicular sweep also failed: {e_retry})")

    # =========================================================================
    # 6. Circular pattern for multiple starts (z1 > 1).
    # =========================================================================
    if z1 > 1:
        patterns = features.circularPatternFeatures
        pattern_entities = adsk.core.ObjectCollection.create()
        pattern_entities.add(sweep_feat)
        pattern_input = patterns.createInput(pattern_entities, component.zConstructionAxis)
        pattern_input.quantity = adsk.core.ValueInput.createByReal(z1)
        pattern_input.totalAngle = adsk.core.ValueInput.createByString("360 deg")
        pattern_input.isSymmetric = False
        try:
            patterns.add(pattern_input)
        except Exception as e_pat:
            # Report a pattern failure to avoid returning a single-start worm
            # when the user requested z1 starts.
            raise RuntimeError(
                f"Worm pattern for {z1} starts failed: {e_pat}. Generation stopped to avoid returning the wrong number of starts."
            )

    # =========================================================================
    # 7. End faces.
    # The extrusion from step 1 sets both faces to the exact length b1.
    # The sweep travels 1.0*pz past each end, so the cutter fully enters and exits
    # and the threads reach both end faces.
    # This avoids BODY_REFERENCE_LOST after deleting split segments.
    # =========================================================================
    try:
        bb = worm_body.boundingBox
        if bb.minPoint.z < -(b1 / 2.0) - 1e-3 or bb.maxPoint.z > (b1 / 2.0) + 1e-3:
            raise RuntimeError(
                "The worm exceeds its expected thread length b1. Actual z range [{:.3f}, {:.3f}] mm, expected [{:.3f}, {:.3f}] mm.".format(
                    bb.minPoint.z * 10.0, bb.maxPoint.z * 10.0, -b1 * 5.0, b1 * 5.0
                )
            )
    except RuntimeError:
        raise
    except Exception:
        pass

    # =========================================================================
    # 8. Fillet or chamfer both helical crest edges. A radius of 0.0 leaves sharp edges.
    # Match helical edges where the outer tip cylinder meets the two cut flanks.
    # =========================================================================
    worm_fillet_r = params.get("worm_fillet_r", 0.0) * scale
    if worm_fillet_r > 1e-4:
        # Cap the fillet or chamfer at 0.35 * m to keep both sides from overlapping at the crest.
        safe_r = min(worm_fillet_r, 0.35 * m)
        tol = 3e-2  # Radial tolerance of 0.3 mm.

        crest_edges = adsk.core.ObjectCollection.create()
        for edge in worm_body.edges:
            try:
                bb = edge.boundingBox
                z_span = bb.maxPoint.z - bb.minPoint.z
                # 1. Require significant Z span to exclude planar end-face arcs and segments.
                if z_span < 0.05:
                    continue

                # 2. Require a spatial curve to exclude straight axial seams (Line3D).
                geom = edge.geometry
                if isinstance(geom, adsk.core.Line3D):
                    continue
                if "Line3D" in str(getattr(geom, "objectType", "")):
                    continue

                # 3. Require span in XY to exclude axial seams on the cylinder.
                xy_span = math.hypot(bb.maxPoint.x - bb.minPoint.x, bb.maxPoint.y - bb.minPoint.y)
                if xy_span < 0.05:
                    continue

                # 4. Check that the edge midpoint is on the tip cylinder of radius ra.
                p_m = edge.pointOnEdge
                r_m = math.hypot(p_m.x, p_m.y)
                if abs(r_m - ra) > tol:
                    continue

                # 5. Check that both edge endpoints are on the same tip cylinder.
                p_s = edge.startVertex.geometry if edge.startVertex else None
                p_e = edge.endVertex.geometry if edge.endVertex else None
                if p_s and abs(math.hypot(p_s.x, p_s.y) - ra) > tol:
                    continue
                if p_e and abs(math.hypot(p_e.x, p_e.y) - ra) > tol:
                    continue

                # 6. Require one adjacent face to be the tip cylinder and the other to be a cut flank.
                faces = edge.faces
                if faces.count == 2:
                    g0 = faces.item(0).geometry
                    g1 = faces.item(1).geometry
                    f0_cyl = isinstance(g0, adsk.core.Cylinder) or "Cylinder" in str(getattr(g0, "objectType", ""))
                    f1_cyl = isinstance(g1, adsk.core.Cylinder) or "Cylinder" in str(getattr(g1, "objectType", ""))
                    # Exclude smooth cylinder seams that have cylindrical faces on both sides.
                    if f0_cyl and f1_cyl:
                        continue
                    # Exactly one side must be cylindrical.
                    if not (f0_cyl or f1_cyl):
                        continue

                crest_edges.add(edge)
            except Exception:
                pass

        if crest_edges.count > 0:
            fillets = features.filletFeatures
            chamfers = features.chamferFeatures
            applied = False

            def is_healthy(feat) -> bool:
                try:
                    if not feat or not feat.isValid:
                        return False
                    hs = getattr(feat, "healthState", None)
                    if hs is not None:
                        if hs == adsk.fusion.FeatureHealthStates.WarningFeatureHealthState:
                            return False
                        if hs == adsk.fusion.FeatureHealthStates.ErrorFeatureHealthState:
                            return False
                    return True
                except Exception:
                    return True

            # Strategy 1: Constant-radius fillet on all edges.
            try:
                f_in = fillets.createInput()
                f_in.edgeSetInputs.addConstantRadiusEdgeSet(
                    crest_edges, adsk.core.ValueInput.createByReal(safe_r), False
                )
                f_feat = fillets.add(f_in)
                if is_healthy(f_feat):
                    applied = True
                else:
                    try:
                        f_feat.deleteMe()
                    except Exception:
                        pass
            except Exception:
                pass

            # Strategy 2: Apply fillets edge by edge if the combined fillet fails.
            if not applied:
                single_fillets = []
                all_single_ok = True
                for i in range(crest_edges.count):
                    try:
                        s_coll = adsk.core.ObjectCollection.create()
                        s_coll.add(crest_edges.item(i))
                        f_in = fillets.createInput()
                        f_in.edgeSetInputs.addConstantRadiusEdgeSet(
                            s_coll, adsk.core.ValueInput.createByReal(safe_r), False
                        )
                        sf = fillets.add(f_in)
                        if is_healthy(sf):
                            single_fillets.append(sf)
                        else:
                            try:
                                sf.deleteMe()
                            except Exception:
                                pass
                            all_single_ok = False
                    except Exception:
                        all_single_ok = False

                if len(single_fillets) > 0 and all_single_ok:
                    applied = True
                elif not all_single_ok:
                    for sf in single_fillets:
                        try:
                            sf.deleteMe()
                        except Exception:
                            pass

            # Strategy 3: Use an equal-distance chamfer if helix curvature prevents filleting.
            if not applied:
                try:
                    ch_in = chamfers.createInput(crest_edges, False)
                    ch_in.setToEqualDistance(adsk.core.ValueInput.createByReal(safe_r))
                    ch_feat = chamfers.add(ch_in)
                    if is_healthy(ch_feat):
                        applied = True
                    else:
                        try:
                            ch_feat.deleteMe()
                        except Exception:
                            pass
                except Exception:
                    pass

            # Strategy 4: Apply equal-distance chamfers edge by edge.
            if not applied:
                for i in range(crest_edges.count):
                    try:
                        s_coll = adsk.core.ObjectCollection.create()
                        s_coll.add(crest_edges.item(i))
                        ch_in = chamfers.createInput(s_coll, False)
                        ch_in.setToEqualDistance(adsk.core.ValueInput.createByReal(safe_r))
                        ch_feat = chamfers.add(ch_in)
                        if is_healthy(ch_feat):
                            applied = True
                        else:
                            try:
                                ch_feat.deleteMe()
                            except Exception:
                                pass
                    except Exception:
                        pass

            # Report an error if all four strategies fail.
            if not applied:
                raise RuntimeError(
                    "Worm tip fillet and chamfer failed. Set Worm Tip Fillet to 0 mm for sharp tips, "
                    "or use a smaller radius and retry."
                )

    # =========================================================================
    # 9. Hide the cutter sketches and guide construction planes.
    # =========================================================================
    for pl in component.constructionPlanes:
        try:
            pl.isLightBulbOn = False
        except Exception:
            pass
    for sk in component.sketches:
        try:
            sk.isLightBulbOn = False
        except Exception:
            pass

    return worm_body
