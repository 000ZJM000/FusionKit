# -*- coding: utf-8 -*-
"""
Fusion sketch generation
===============

Write the calculated pulley geometry to a Fusion sketch.
Keep Fusion API geometry creation here and perform the geometry calculations in geometry.py.

Units
--------

Fusion uses centimeters internally. geometry.py uses millimeters.
Multiply each coordinate and radius by MM = 0.1 before passing it to Fusion.

Sketch contents
--------

One sketch contains:

    ┌ Closed tooth profile for extrusion
    │     Each HTD tooth pitch with fillets has 7 segments: right flank, right root arc, left root arc, left flank, left fillet, outside arc, and right fillet.
    │     Split the root at its lowest point to create a vertex for groove depth dimensions.
    │     The full closed loop has 7 × tooth count segments, or 5 × tooth count without fillets. Joins are tangent.
    ├ Pitch circle (construction)
    ├ Root circle (construction)
    ├ Outside circle (optional construction)
    ├ Nominal groove opening width (optional construction)
    └ Groove centerline (optional construction)
"""

import math
import time

import adsk.core
import adsk.fusion

from . import geometry as G
from . import gt as GT

# Fusion length units are cm.
MM = 0.1

# Default construction geometry name prefix.
PREFIX_TMP = '__tpg_tmp_'


# ---------------------------------------------------------------------------
# Fusion geometry helpers
# ---------------------------------------------------------------------------

def _pt(x_mm, y_mm, z_mm=0.0):
    """Create a Point3D from millimeter coordinates."""
    return adsk.core.Point3D.create(x_mm * MM, y_mm * MM, z_mm * MM)


def _val(v):
    """Create a ValueInput from a millimeter value."""
    return adsk.core.ValueInput.createByReal(v * MM)


def find_sketch(component, name):
    """Look up a sketch by name. Return None when absent."""
    for i in range(component.sketches.count):
        sk = component.sketches.item(i)
        if sk.name == name:
            return sk
    return None


def delete_sketch(sketch):
    """Delete a sketch safely."""
    try:
        if sketch is not None and sketch.isValid:
            return sketch.deleteMe() is not False
    except Exception:
        pass
    return False


# ---------------------------------------------------------------------------
# Draw the profile
# ---------------------------------------------------------------------------

def resolve_center_point(sketch, ent):
    """Convert the selected entity to sketch-plane coordinates (cx, cy) in mm."""
    if ent is None:
        return 0.0, 0.0
    if isinstance(ent, (tuple, list)) and len(ent) >= 2:
        return float(ent[0]), float(ent[1])
    try:
        pt_world = None
        # SketchCircle/SketchArc.worldGeometry is a Circle3D/Arc3D, not
        # Point3D. Prefer the actual center point, including assembly context.
        if hasattr(ent, 'centerSketchPoint') and ent.centerSketchPoint:
            center = ent.centerSketchPoint
            pt_world = getattr(center, 'worldGeometry', None)
            if pt_world is None:
                pt_world = center.geometry
        elif hasattr(ent, 'worldGeometry'):
            pt_world = ent.worldGeometry
        elif hasattr(ent, 'geometry'):
            pt_world = ent.geometry
        elif hasattr(ent, 'center'):
            pt_world = ent.center

        if hasattr(pt_world, 'center'):
            pt_world = pt_world.center
        if pt_world is not None:
            if hasattr(sketch, 'modelToSketchSpace'):
                pt_sk = sketch.modelToSketchSpace(pt_world)
                return pt_sk.x * 10.0, pt_sk.y * 10.0
            else:
                return getattr(pt_world, 'x', 0.0) * 10.0, getattr(pt_world, 'y', 0.0) * 10.0
    except Exception as err:
        raise ValueError('Could not read the selected center point: {0}'.format(err))
    raise ValueError('The selected entity has no usable point or circle center.')


def _add_arc(sketch, arc, cx=0.0, cy=0.0):
    """Draw a geometry.Arc at center offset (cx, cy) and return the SketchArc."""
    curves = sketch.sketchCurves
    return curves.sketchArcs.addByThreePoints(
        _pt(arc.start[0] + cx, arc.start[1] + cy),
        _pt(arc.mid[0] + cx, arc.mid[1] + cy),
        _pt(arc.end[0] + cx, arc.end[1] + cy))


def _add_line(sketch, line, cx=0.0, cy=0.0):
    """Draw a geometry.Line at center offset (cx, cy) and return the SketchLine."""
    curves = sketch.sketchCurves
    return curves.sketchLines.addByTwoPoints(
        _pt(line.start[0] + cx, line.start[1] + cy),
        _pt(line.end[0] + cx, line.end[1] + cy))


def draw_profile(sketch, result, cx=0.0, cy=0.0, created=None):
    """Draw the closed tooth profile and return its entity count.

    Get the solved HTD or GT curve chain from geometry.closed_chain().
    """
    chain = G.closed_chain(result)
    n = 0
    for ent in chain:
        if isinstance(ent, G.Arc):
            curve = _add_arc(sketch, ent, cx=cx, cy=cy)
        elif isinstance(ent, G.Line):
            curve = _add_line(sketch, ent, cx=cx, cy=cy)
        else:
            raise TypeError('Unsupported profile entity: {0}'.format(type(ent).__name__))
        if created is not None:
            created.append(curve)
        n += 1
    return n


def draw_gt_compact(sketch, result, cx=0.0, cy=0.0, created=None):
    """Write C2 analytic-branch approximations with single interior knots.

    Keep genuine branch boundaries and the root vertex, not sampling corners.
    """
    splines = sketch.sketchCurves.sketchFixedSplines
    nurbs_type = adsk.core.NurbsCurve3D
    curves = GT.prepare_smooth_profile(result)
    halves = [(curve.control, curve.knots) for curve in curves]
    halves.extend(([(-x, y) for x, y in reversed(curve.control)],
                   [1 - knot for knot in reversed(curve.knots)])
                  for curve in reversed(curves))
    outer_arcs = G.tip_arcs(result)
    n = 0
    for index in range(result.teeth):
        angle = index * result.pitch_angle
        for control, knots in halves:
            points = [G._rot(point, angle) for point in control]
            nurbs = nurbs_type.createNonRational(
                [_pt(x + cx, y + cy) for x, y in points], 3, knots, False)
            if nurbs is None:
                raise RuntimeError('Fusion could not create the NURBS curve definition.')
            curve = splines.addByNurbsCurve(nurbs)
            if curve is None:
                raise RuntimeError('Fusion could not create a fixed spline.')
            if created is not None:
                created.append(curve)
            n += 1
        curve = _add_arc(sketch, outer_arcs[index], cx=cx, cy=cy)
        if created is not None:
            created.append(curve)
        n += 1
    return n


def _begin_batch(component, sketch, is_existing):
    """Defer existing sketches only at their timeline position (Autodesk rule)."""
    before = sketch.isComputeDeferred
    timeline, marker = None, None
    can_defer = not is_existing
    if is_existing and not before:
        design = getattr(component, 'parentDesign', None)
        timeline = getattr(design, 'timeline', None)
        feature = getattr(sketch, 'timelineObject', None)
        if timeline is not None and feature is not None:
            marker = timeline.markerPosition
            try:
                can_defer = feature.rollTo(False) is True
            except Exception:
                timeline.markerPosition = marker
                timeline, marker = None, None
            if not can_defer and timeline is not None:
                timeline.markerPosition = marker
                timeline, marker = None, None
        else:
            timeline = None
    try:
        if can_defer and not before:
            sketch.isComputeDeferred = True
    except Exception:
        if timeline is not None:
            timeline.markerPosition = marker
        raise
    return before, timeline, marker, can_defer and not before


def _end_batch(sketch, state):
    before, timeline, marker, changed = state
    try:
        if changed:
            sketch.isComputeDeferred = before
    finally:
        if timeline is not None:
            timeline.markerPosition = marker


def draw_profile_sampled(sketch, result, tolerance=0.01, cx=0.0, cy=0.0,
                         created=None):
    """Approximate the profile with a polyline as a fallback.

    Use this if exact arcs fail, for example when extreme parameters prevent closure.
    """
    chain = G.closed_chain(result)
    pts = G.sample_chain(chain, tolerance=tolerance)
    if len(pts) < 3:
        return 0
    lines = sketch.sketchCurves.sketchLines
    first = None
    prev = None
    n = 0
    for p in pts:
        cur = _pt(p[0] + cx, p[1] + cy)
        if prev is not None:
            ln = lines.addByTwoPoints(prev, cur)
            if created is not None:
                created.append(ln)
            if first is None:
                first = ln
            n += 1
        prev = cur
    # Close the loop.
    if first is not None and prev is not None:
        ln = lines.addByTwoPoints(prev, _pt(pts[0][0] + cx, pts[0][1] + cy))
        if created is not None:
            created.append(ln)
        n += 1
    return n


def draw_construction_circles(sketch, result, pitch=True, root=True,
                              outer=False, mouth=False, centerline=False,
                              cx=0.0, cy=0.0, created=None):
    """Draw construction circles and lines for pitch, root, outside, groove opening, and centerline.

    Return the sketch curves as references for dimensions and visual checks.
    """
    circles = sketch.sketchCurves.sketchCircles
    lines = sketch.sketchCurves.sketchLines
    out = []
    origin = _pt(cx, cy)

    def remember(curve):
        if created is not None:
            created.append(curve)
        curve.isConstruction = True
        return curve

    if pitch:
        c = remember(circles.addByCenterRadius(origin, result.pitch_radius * MM))
        out.append(('Pitch Circle', c))
    if root:
        c = remember(circles.addByCenterRadius(origin, result.groove_lowest * MM))
        out.append(('Root Circle', c))
    if outer:
        c = remember(circles.addByCenterRadius(origin, result.outer_radius * MM))
        out.append(('Outside Circle', c))
    if mouth:
        p_flank_r = getattr(result, 'tip_flank_right', None)
        p_flank_l = getattr(result, 'tip_flank_left', None)
        if p_flank_r is None or p_flank_l is None:
            p_flank_r = getattr(result, 'theoretical_sharp_right', None)
            p_flank_l = getattr(result, 'theoretical_sharp_left', None)
        if p_flank_r is not None and p_flank_l is not None:
            p_l = _pt(p_flank_l[0] + cx, p_flank_l[1] + cy)
            p_r = _pt(p_flank_r[0] + cx, p_flank_r[1] + cy)
            m_line = remember(lines.addByTwoPoints(p_l, p_r))
            out.append(('Nominal Groove Width Line', m_line))
    if centerline:
        # Draw the main groove centerline along Y through the origin, root midpoint, and outside circle.
        y_low = result.groove_lowest - 1.0
        y_high = result.outer_radius + 1.0
        p_low = _pt(cx, cy + y_low)
        p_high = _pt(cx, cy + y_high)
        c_line = remember(lines.addByTwoPoints(p_low, p_high))
        out.append(('Groove Centerline', c_line))
    return out


def _remove_created(created):
    """Remove only this operation's entities, in reverse creation order."""
    failed = []
    for curve in reversed(created):
        try:
            if getattr(curve, 'isValid', True) and curve.deleteMe() is False:
                failed.append(curve)
        except Exception:
            failed.append(curve)
    if failed:
        raise RuntimeError('Could not roll back {0} new sketch entities.'.format(len(failed)))
    del created[:]


# ---------------------------------------------------------------------------
# Text labels
# ---------------------------------------------------------------------------

def draw_labels(sketch, items, cx=0.0, cy=0.0):
    """Add optional sketch text. A text failure leaves the profile intact.

    items: [(text, x_mm, y_mm, text_height_mm), ...]

    SketchTexts.createInput3 expects an expression first, with literal text in single quotes,
    and a ValueInput height in cm second.
    """
    texts = sketch.sketchTexts
    made = 0
    for text, x, y, h in items:
        try:
            expr = "'{0}'".format(str(text).replace("'", "''"))
            if hasattr(texts, 'createInput3'):
                inp = texts.createInput3(expr, _val(h))
            else:
                # Before November 2025, createInput2 used a numeric cm height
                # and accepted literal text without enclosing quotes.
                inp = texts.createInput2(str(text), h * MM)
            inp.setAsMultiLine(
                _pt(x + cx, y + cy),
                _pt(x + cx + max(h * 6.0, 1.0), y + cy + h),
                adsk.core.HorizontalAlignments.LeftHorizontalAlignment,
                adsk.core.VerticalAlignments.BottomVerticalAlignment,
                0.0)
            texts.add(inp)
            made += 1
        except Exception:
            pass
    return made


# ---------------------------------------------------------------------------
# Main sketch entry point
# ---------------------------------------------------------------------------

def build(component, result, opts):
    """Generate a timing pulley sketch in component.

    Parameters
    ----
    component          adsk.fusion.Component receiving the sketch
    result     geometry.GrooveResult
    opts       dict:
        sketch_name         Sketch name
        replace             Replace a sketch of the same name
        target_plane        Optional placement PlanarFace, ConstructionPlane, or Sketch
        center_point        Optional center point entity
        center / (cx, cy)   Optional center offset in mm
        draw_pitch_circle   Add pitch circle
        draw_root_circle    Add root circle
        draw_outer_circle   Add outside circle
        labels              Add text labels
        sampled_fallback    Draw a polyline if exact arcs fail

    Return a dict: { 'sketch': Sketch, 'arc_count': int, 'profile_count': int,
                'messages': [str], 'ok': bool, 'center': (float, float) }
    """
    messages = []
    started = time.perf_counter()
    timings = {}
    if result is None or not result.ok:
        raise ValueError('Invalid geometry result. The sketch was left unchanged.')
    name = opts.get('sketch_name') or 'Timing Pulley'

    target_plane = opts.get('target_plane')
    # Profile cannot be passed to Sketches.add; its parent sketch is usable.
    if target_plane is not None and not hasattr(target_plane, 'sketchCurves'):
        parent_sketch = getattr(target_plane, 'parentSketch', None)
        if parent_sketch is not None:
            target_plane = parent_sketch
    is_existing_sketch = (
        target_plane is not None and (
            isinstance(target_plane, adsk.fusion.Sketch) or
            hasattr(target_plane, 'sketchCurves')
        )
    )

    existing = None
    if is_existing_sketch:
        sketch = target_plane
    else:
        # Build the replacement first; keep the original until success.
        existing = find_sketch(component, name)
        if existing is not None:
            if not opts.get('replace', False):
                base_name = name
                idx = 1
                while find_sketch(component, '{0} ({1})'.format(base_name, idx)):
                    idx += 1
                name = '{0} ({1})'.format(base_name, idx)

        sketches = component.sketches
        plane = target_plane if target_plane is not None else component.xYConstructionPlane
        sketch = sketches.add(plane)
        sketch.name = name

    created = []
    arc_count = 0
    compact_used = False
    smooth_requested = bool(getattr(result, 'half_profile_points', None)) and opts.get('compact_gt', True)
    try:
        # Calculate center offset (cx, cy).
        cx, cy = 0.0, 0.0
        center_arg = opts.get('center')
        if isinstance(center_arg, (tuple, list)) and len(center_arg) >= 2:
            cx, cy = float(center_arg[0]), float(center_arg[1])
        elif 'cx' in opts or 'cy' in opts:
            cx = float(opts.get('cx', 0.0))
            cy = float(opts.get('cy', 0.0))
        elif opts.get('center_point') is not None:
            cx, cy = resolve_center_point(sketch, opts['center_point'])
        if not (math.isfinite(cx) and math.isfinite(cy)):
            raise ValueError('Center coordinates must be finite.')

        batch = _begin_batch(component, sketch, is_existing_sketch)
        draw_started = time.perf_counter()
        try:
            try:
                if smooth_requested:
                    try:
                        arc_count = draw_gt_compact(sketch, result, cx=cx, cy=cy, created=created)
                        compact_used = True
                    except Exception as err:
                        _remove_created(created)
                        raise RuntimeError('Could not write smooth GT curves. Generation was rolled back: {0}'.format(err)) from err
                else:
                    arc_count = draw_profile(sketch, result, cx=cx, cy=cy, created=created)
            except Exception as err:
                if smooth_requested or not opts.get('sampled_fallback', True):
                    raise
                # Remove the incomplete exact chain before drawing fallback.
                _remove_created(created)
                messages.append('Could not draw exact arcs: {0}'.format(err))
                arc_count = draw_profile_sampled(
                    sketch, result, cx=cx, cy=cy, created=created,
                    tolerance=getattr(result, 'approximation_tolerance', 0.01))
                messages.append('Used a polyline approximation ({0} segments).'.format(arc_count))

            cons = draw_construction_circles(
                sketch, result,
                pitch=opts.get('draw_pitch_circle', True),
                root=opts.get('draw_root_circle', True),
                outer=opts.get('draw_outer_circle', False),
                mouth=opts.get('draw_mouth_line', False),
                centerline=opts.get('draw_center_line', False),
                cx=cx, cy=cy, created=created)

            # User geometry in an existing sketch must remain editable.
            fixed_spline_type = getattr(adsk.fusion, 'SketchFixedSpline', ())
            for curve in created:
                if isinstance(curve, fixed_spline_type):
                    continue
                try:
                    curve.isFixed = True
                except Exception:
                    pass
        finally:
            timings['draw_seconds'] = time.perf_counter() - draw_started
            compute_started = time.perf_counter()
            _end_batch(sketch, batch)
            timings['compute_seconds'] = time.perf_counter() - compute_started

        profile_started = time.perf_counter()
        profile_count = sketch.profiles.count
        timings['profile_seconds'] = time.perf_counter() - profile_started
        if profile_count == 0:
            raise ValueError('The sketch contains no valid profiles. Generation was rolled back.')
        if existing is not None and opts.get('replace', False):
            if not delete_sketch(existing):
                raise RuntimeError('Could not replace the sketch of the same name. The existing sketch was kept.')
    except Exception:
        if is_existing_sketch:
            _remove_created(created)
        else:
            delete_sketch(sketch)
        raise

    timings['total_seconds'] = time.perf_counter() - started
    return {
        'ok': profile_count > 0,
        'sketch': sketch,
        'arc_count': arc_count,
        'profile_count': profile_count,
        'messages': messages,
        'construction': cons,
        'center': (cx, cy),
        'compact_used': compact_used,
        'source_segment_count': len(G.closed_chain(result)),
        'timings': timings,
    }


def label_items(result, opts):
    """Generate text label items in sketch coordinates (mm)."""
    items = []
    rp = result.pitch_radius
    items.append(('Pitch ⌀{0:.2f}'.format(result.pitch_diameter), 0.0, rp * 0.35, rp * 0.06))
    items.append(('Outside ⌀{0:.2f}'.format(result.outer_diameter),
                  rp * 0.35, result.outer_radius * 0.72, rp * 0.05))
    items.append(('Root ⌀{0:.2f}'.format(result.root_diameter),
                  -rp * 0.75, -rp * 0.55, rp * 0.05))
    return items


def clear_temporary(component, prefix=PREFIX_TMP):
    """Delete temporary sketches with the given name prefix."""
    removed = 0
    to_del = []
    for i in range(component.sketches.count):
        sk = component.sketches.item(i)
        if sk.name.startswith(prefix):
            to_del.append(sk)
    for sk in to_del:
        if delete_sketch(sk):
            removed += 1
    return removed
