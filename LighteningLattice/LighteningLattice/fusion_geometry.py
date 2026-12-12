"""Fusion entity sampling, world/plane transforms, preview and closed sketch output."""
from dataclasses import dataclass
import math
import adsk.core
import adsk.fusion
from .lib import geometry as g
from .lib.engine import Scene, Region
from .lib.curves import compact_ring


def items(collection):
    return [collection.item(i) for i in range(collection.count)]


@dataclass
class Frame:
    origin: object
    u: tuple
    v: tuple
    n: tuple

    @classmethod
    def from_face(cls, face):
        plane = adsk.core.Plane.cast(face.geometry)
        if not plane:
            raise ValueError("Select a planar face. Curved faces are unsupported.")
        normal = plane.normal
        normal.normalize()
        n = (normal.x, normal.y, normal.z)
        reference = (1, 0, 0) if abs(n[0]) < 0.85 else (0, 1, 0)
        dot = sum(a*b for a, b in zip(reference, n))
        u = tuple(a-dot*b for a, b in zip(reference, n))
        length = math.sqrt(sum(a*a for a in u))
        u = tuple(a/length for a in u)
        v = (n[1]*u[2]-n[2]*u[1], n[2]*u[0]-n[0]*u[2], n[0]*u[1]-n[1]*u[0])
        return cls(plane.origin, u, v, n)

    def to_2d(self, point, check=True, tolerance=0.02):
        delta = (point.x-self.origin.x, point.y-self.origin.y, point.z-self.origin.z)
        if check and abs(sum(a*b for a, b in zip(delta, self.n))) * 10 > tolerance * 2:
            raise ValueError("The selected region or curve must lie in the same plane as the target face. Project it onto the target plane first.")
        return tuple(sum(a*b for a, b in zip(delta, axis))*10 for axis in (self.u, self.v))

    def to_world(self, point, lift=0):
        return adsk.core.Point3D.create(*[
            origin + (point[0]*u + point[1]*v + lift*n)/10
            for origin, u, v, n in zip((self.origin.x, self.origin.y, self.origin.z),
                                     self.u, self.v, self.n)])


def sample_curve(entity, frame, tolerance):
    edge = adsk.fusion.BRepEdge.cast(entity)
    curve = adsk.fusion.SketchCurve.cast(entity)
    if edge:
        evaluator = edge.evaluator
    elif curve:
        evaluator = curve.worldGeometry.evaluator
    else:
        raise ValueError("Select a model edge or sketch curve.")
    success, start, end = evaluator.getParameterExtents()
    if not success:
        raise ValueError("Could not read the curve parameter range.")
    success, points = evaluator.getStrokes(start, end, tolerance/10)
    if not success or len(points) < 2:
        raise ValueError("Could not sample the selected curve. Check its geometry or increase the tolerance.")
    values = [frame.to_2d(p, tolerance=tolerance) for p in points]
    closed = math.dist(values[0], values[-1]) < tolerance/5
    if closed:
        values.pop()
    return values, closed


def stitch(parts, tolerance):
    remaining = [list(p) for p in parts if len(p) >= 2]
    if not remaining:
        raise ValueError("Empty profile.")
    chain = remaining.pop(0)
    while remaining:
        best = min(((math.dist(chain[-1], path[0]), i, False) for i, path in enumerate(remaining)),
                   default=(float("inf"), 0, False))
        reverse_best = min(((math.dist(chain[-1], path[-1]), i, True) for i, path in enumerate(remaining)),
                           default=(float("inf"), 0, False))
        distance, index, reverse = min(best, reverse_best)
        if distance > max(0.0001, tolerance/4):
            raise ValueError("The profile is open. Its edges could not be joined reliably.")
        path = remaining.pop(index)
        if reverse:
            path.reverse()
        chain.extend(path[1:])
    if math.dist(chain[0], chain[-1]) > max(0.0001, tolerance/4):
        raise ValueError("The profile is open.")
    return chain[:-1]


def face_region(face, frame, tolerance):
    outers, holes = [], []
    for loop in items(face.loops):
        pieces = []
        for edge in items(loop.edges):
            points, closed = sample_curve(edge, frame, tolerance)
            pieces.append(points + [points[0]] if closed else points)
        ring = stitch(pieces, tolerance)
        (outers if loop.isOuter else holes).append(ring)
    if len(outers) != 1:
        raise ValueError("The target face needs one outer loop. Run the generator separately for each disconnected region.")
    return Region(outers[0], holes)


def profile_region(profile, frame, tolerance):
    outers, holes = [], []
    for loop in items(profile.profileLoops):
        pieces = []
        for curve in items(loop.profileCurves):
            # ProfileCurve.geometry is in sketch space; sketchEntity.worldGeometry
            # is wrong for trimmed ProfileCurves, so transform sampled geometry.
            evaluator = curve.geometry.evaluator
            success, start, end = evaluator.getParameterExtents()
            if not success:
                raise ValueError("Could not read the sketch profile curves.")
            success, points = evaluator.getStrokes(start, end, tolerance/10)
            if not success:
                raise ValueError("Could not read the sketch profile.")
            pieces.append([frame.to_2d(profile.parentSketch.sketchToModelSpace(p),
                                       tolerance=tolerance) for p in points])
        (outers if loop.isOuter else holes).append(stitch(pieces, tolerance))
    if len(outers) != 1:
        raise ValueError("A sketch keepout region needs one outer loop.")
    return Region(outers[0], holes)


def point_2d(entity, frame, tolerance):
    point = adsk.fusion.SketchPoint.cast(entity)
    vertex = adsk.fusion.BRepVertex.cast(entity)
    if point:
        return frame.to_2d(point.worldGeometry, tolerance=tolerance)
    if vertex:
        return frame.to_2d(vertex.geometry, tolerance=tolerance)
    raise ValueError("Select a sketch point or model vertex.")


def read_scene(face, selections, config):
    frame = Frame.from_face(face)
    scene = Scene(face_region(face, frame, config.tolerance))
    for entity in selections.get("avoid", []):
        other_face = adsk.fusion.BRepFace.cast(entity)
        profile = adsk.fusion.Profile.cast(entity)
        if other_face:
            if not adsk.core.Plane.cast(other_face.geometry):
                raise ValueError("Select coplanar faces for keepouts. Cylindrical holes are detected automatically.")
            scene.avoids.append(face_region(other_face, frame, config.tolerance))
        elif profile:
            scene.avoids.append(profile_region(profile, frame, config.tolerance))
        else:
            raise ValueError("For keepouts, select a coplanar face or closed sketch profile.")
    for entity in selections.get("avoid_curves", []):
        scene.avoid_curves.append(sample_curve(entity, frame, config.tolerance))
    for entity in selections.get("avoid_points", []):
        scene.avoid_points.append(point_2d(entity, frame, config.tolerance))
    for key in ("ribs", "overrides"):
        for entity in selections.get(key, []):
            curve = adsk.fusion.SketchCurve.cast(entity)
            if curve and config.ignore_construction and curve.isConstruction:
                continue
            getattr(scene, key).append(sample_curve(entity, frame, config.tolerance))
    for key in ("seeds", "attractors"):
        for entity in selections.get(key, []):
            getattr(scene, key).append(point_2d(entity, frame, config.tolerance))
    return frame, scene


def show_preview(component, frame, result):
    group = component.customGraphicsGroups.add()
    coordinates, lengths = [], []
    for hole in result.holes:
        for path in hole:
            lengths.append(len(path)+1)
            for point in path + path[:1]:
                world = frame.to_world(point, 0.03)
                coordinates.extend((world.x, world.y, world.z))
    lines = group.addLines(adsk.fusion.CustomGraphicsCoordinates.create(coordinates), [], True, lengths)
    lines.color = adsk.fusion.CustomGraphicsSolidColorEffect.create(adsk.core.Color.create(30, 210, 175, 255))
    lines.weight = 2
    group.isSelectable = False
    return group


def write_sketch(design, face, frame, result, config, name, smooth=True, progress=None):
    # Root ownership keeps proxy geometry and world-space coordinates consistent,
    # including rotated nested component occurrences.
    sketch = design.rootComponent.sketches.addWithoutEdges(face)
    if not sketch:
        raise RuntimeError("Fusion could not create a sketch on the selected face.")
    sketch.name = name
    sketch.isComputeDeferred = True
    try:
        for index, component in enumerate(result.holes):
            if progress:
                progress(index, len(result.holes))
            for path in component:
                segments = compact_ring(path, config.tolerance, smooth)
                previous, first = None, None
                for segment in segments:
                    kind = segment[0]

                    def to_sketch(point):
                        return sketch.modelToSketchSpace(frame.to_world(point))

                    if kind == "circle":
                        curve = sketch.sketchCurves.sketchCircles.addByCenterRadius(
                            to_sketch(segment[1]), segment[2]/10)
                    else:
                        start = previous if previous else to_sketch(segment[1])
                        # Explicitly share endpoints to avoid microscopic open profiles.
                        end = first if first and segment is segments[-1] else to_sketch(segment[-1])
                        if kind == "arc":
                            curve = sketch.sketchCurves.sketchArcs.addByThreePoints(start, to_sketch(segment[2]), end)
                        else:
                            curve = sketch.sketchCurves.sketchLines.addByTwoPoints(start, end)
                        if first is None:
                            first = curve.startSketchPoint
                        previous = curve.endSketchPoint
                    curve.isFixed = True
    except Exception:
        sketch.isComputeDeferred = False
        sketch.deleteMe()
        raise
    sketch.isComputeDeferred = False
    sketch.areProfilesShown = True
    # Each contour adds one planar region, including a separate protected island.
    # Unexpected profiles indicate an open loop or a spurious micro-region.
    expected_profiles = sum(len(component) for component in result.holes)
    if sketch.profiles.count != expected_profiles:
        count = sketch.profiles.count
        sketch.deleteMe()
        raise RuntimeError(f"The sketch contains {count} closed regions. Expected {expected_profiles} ."
                           "Disable arc merging and retry, or increase the minimum hole width.")
    return sketch


def cut_sketch(design, sketch, body, frame, result, mode, depth, flip=False, source_face=None):
    # Classify each profile by a point inside its outer loop. An inner protected
    # island is also a Fusion profile and MUST NOT be extruded accidentally.
    collection = adsk.core.ObjectCollection.create()
    cutters = [g.oriented(g.encode(ring), index == 0)
               for component in result.holes for index, ring in enumerate(component)]
    for profile in items(sketch.profiles):
        # Compare actual filled regions, including inner boundaries. An island
        # profile has zero overlap with the intended cutters and is excluded.
        ring = profile_region(profile, frame, 0.002)
        candidate = ring.paths()
        overlap = g.boolean(candidate, cutters, g.pc.CT_INTERSECTION)
        expected = g.area(candidate)
        if expected > 1e-8 and g.area(overlap)/expected > 0.995:
            collection.add(profile)
    if collection.count != len(result.holes):
        raise RuntimeError(f"Cut profile check failed: found {collection.count} holes. Expected {len(result.holes)} ."
                           "Choose Sketch Only, inspect the profiles, and extrude the cut manually.")
    extrudes = design.rootComponent.features.extrudeFeatures
    request = extrudes.createInput(collection, adsk.fusion.FeatureOperations.CutFeatureOperation)
    if mode == "through":
        request.setTwoSidesExtent(adsk.fusion.ThroughAllExtentDefinition.create(),
                                  adsk.fusion.ThroughAllExtentDefinition.create())
    else:
        # Choose the side entering the selected body from the actual face normal.
        face = source_face or sketch.referencePlane
        normal_ok, outward = face.evaluator.getNormalAtPoint(face.pointOnFace)
        if not normal_ok:
            raise RuntimeError("Could not determine the cut direction. Choose Sketch Only.")
        world_step = frame.to_world((0, 0), 1)
        a = sketch.modelToSketchSpace(frame.origin)
        b = sketch.modelToSketchSpace(world_step)
        normal_sign = 1 if b.z > a.z else -1
        aligned = outward.x*frame.n[0] + outward.y*frame.n[1] + outward.z*frame.n[2]
        sign = -normal_sign if aligned >= 0 else normal_sign
        if flip:
            sign *= -1
        direction = (adsk.fusion.ExtentDirections.PositiveExtentDirection if sign > 0
                     else adsk.fusion.ExtentDirections.NegativeExtentDirection)
        request.setOneSideExtent(adsk.fusion.DistanceExtentDefinition.create(
            adsk.core.ValueInput.createByReal(depth/10)), direction)
    request.participantBodies = [body]
    feature = extrudes.add(request)
    feature.name = "Lightening Lattice · Cut"
    sketch.isLightBulbOn = False
    return feature
