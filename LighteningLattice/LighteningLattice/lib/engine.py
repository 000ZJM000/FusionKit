"""Host-independent, tested lightening geometry pipeline."""
from dataclasses import asdict, dataclass, field
import math
import time
from . import geometry as g
from .patterns import PATTERNS, make_cells


@dataclass
class Config:
    pattern: str = "hex"
    pitch: float = 12.0
    density: float = 1.0
    web: float = 1.5
    border: float = 3.0
    hole_margin: float = 3.0
    avoid_margin: float = 3.0
    point_radius: float = 4.0
    rib_width: float = 3.0
    override_width: float = 5.0
    angle: float = 0.0
    offset_x: float = 0.0
    offset_y: float = 0.0
    fillet: float = 0.8
    min_width: float = 1.0
    min_area: float = 2.0
    tolerance: float = 0.02
    aspect: float = 2.5
    seed: int = 42
    relaxation: int = 1
    partial: bool = True
    gradient: str = "none"
    gradient_strength: float = 0.5
    attractor_radius: float = 30.0
    reinforcement: float = 0.0
    reinforcement_distance: float = 12.0
    target_open: float = 0.0
    max_cells: int = 4000
    bridge_islands: bool = True
    ignore_construction: bool = True

    def validate(self):
        for key, value in asdict(self).items():
            if isinstance(value, (int, float)) and not math.isfinite(value):
                raise ValueError(f"Parameter {key} must be finite.")
        if self.pattern not in PATTERNS:
            raise ValueError("Unknown lattice pattern.")
        if not 0.1 <= self.pitch <= 100000 or not 0.05 <= self.density <= 20:
            raise ValueError("Cell spacing must be 0.1–100000 mm and density multiplier must be 0.05–20.")
        if not 0.05 <= self.web <= 100000:
            raise ValueError("Minimum web thickness is 0.05 mm.")
        for key in ("border", "hole_margin", "avoid_margin", "point_radius", "rib_width",
                    "override_width", "fillet", "min_width", "min_area", "reinforcement"):
            if getattr(self, key) < 0:
                raise ValueError(f"{key} must be nonnegative.")
        if self.rib_width < 0.05 or self.point_radius < 0.05 or self.override_width < 0.05:
            raise ValueError("Rib thickness, local web width, and point protection radius must each be at least 0.05 mm.")
        if not 0.001 <= self.tolerance <= 0.2:
            raise ValueError("Curve tolerance must be 0.001–0.2 mm.")
        if self.web < 4 * self.tolerance:
            raise ValueError("Web thickness must be at least four times the curve tolerance. Reduce the tolerance.")
        if not 0 <= self.gradient_strength <= 0.95:
            raise ValueError("Grading strength must be 0–0.95.")
        if self.gradient not in ("none", "x", "y", "radial", "attractor"):
            raise ValueError("Unknown grading mode.")
        if self.attractor_radius <= 0 or self.reinforcement_distance <= 0:
            raise ValueError("Grading and local reinforcement influence distances must be positive.")
        if not 0 <= self.target_open <= 95:
            raise ValueError("Target open area must be between 0% (off) and 95%.")
        if not 1.1 <= self.aspect <= 20 or not 0 <= self.relaxation <= 4:
            raise ValueError("Slot aspect ratio must be 1.1–20 and relaxation iterations must be 0–4.")
        if not 100 <= self.max_cells <= 10000:
            raise ValueError("The maximum cell count must be 100–10000.")
        if self.pattern != "pocket" and self.web >= self.pitch / math.sqrt(self.density):
            raise ValueError("Web thickness must be less than the actual cell spacing.")


@dataclass
class Region:
    outer: list
    holes: list = field(default_factory=list)

    def paths(self):
        result = [g.oriented(g.encode(self.outer))]
        result.extend(g.oriented(g.encode(hole), False) for hole in self.holes)
        return result


@dataclass
class Scene:
    face: Region
    avoids: list = field(default_factory=list)
    avoid_curves: list = field(default_factory=list)  # (points, closed)
    avoid_points: list = field(default_factory=list)
    ribs: list = field(default_factory=list)  # (points, closed)
    overrides: list = field(default_factory=list)  # local edge/rib width override
    seeds: list = field(default_factory=list)
    attractors: list = field(default_factory=list)


@dataclass
class Result:
    holes: list  # each item is [outer contour, inner contours...] in mm
    safe_paths: list
    face_paths: list
    removed_area: float
    face_area: float
    open_percent: float
    candidates: int
    segments: int
    elapsed: float
    warnings: list
    opening_scale: float = 1.0


class Cancelled(Exception):
    pass


def make_domain(scene, config):
    # Three chord tolerances protect the exact CAD edge and arc reconstruction.
    guard = 3 * config.tolerance
    outer = [g.oriented(g.encode(scene.face.outer))]
    safe = g.offset(outer, -config.border - guard, config.tolerance)
    protected = []
    for hole in scene.face.holes:
        protected += g.offset([g.oriented(g.encode(hole))], config.hole_margin + guard,
                              config.tolerance, True)
    for region in scene.avoids:
        protected += g.offset(region.paths(), config.avoid_margin + guard, config.tolerance, True)
    for points, closed in scene.avoid_curves:
        protected += g.stroke(points, config.avoid_margin + guard, config.tolerance, closed)
    for point in scene.avoid_points:
        protected.append(g.disk(point, config.point_radius + config.avoid_margin + guard,
                                config.tolerance))
    for points, closed in scene.ribs:
        protected += g.stroke(points, config.rib_width / 2 + guard, config.tolerance, closed)
    for points, closed in scene.overrides:
        protected += g.stroke(points, config.override_width / 2 + guard, config.tolerance, closed)
    protected = g.boolean(protected)
    # Keep each protected island attached to the perimeter. This also protects the
    # annulus around an existing hole when a large pocket would otherwise isolate it.
    bridges = []
    if config.bridge_islands:
        boundary = scene.face.outer
        for component in g.components(protected):
            contour = g.decode(component[0])
            if not any(g.contains(outer, p) for p in contour):
                continue
            closest = None
            for point in contour:
                target, distance = g.nearest_on_path(point, boundary)
                if closest is None or distance < closest[0]:
                    closest = distance, point, target
            if closest and closest[0] > guard:
                bridges += g.stroke([closest[1], closest[2]], config.web / 2 + guard,
                                    config.tolerance)
    blocked = g.boolean(protected + bridges)
    safe = g.boolean(safe, blocked, g.pc.CT_DIFFERENCE)
    return safe, protected


def opening_factor(center, box, scene, config):
    x0, y0, x1, y1 = box
    if config.gradient == "x":
        value = (center[0] - x0) / max(x1 - x0, 1e-8)
    elif config.gradient == "y":
        value = (center[1] - y0) / max(y1 - y0, 1e-8)
    elif config.gradient == "radial":
        middle = ((x0 + x1) / 2, (y0 + y1) / 2)
        value = min(1, math.dist(center, middle) / max(math.hypot(x1-x0, y1-y0) / 2, 1e-8))
    elif config.gradient == "attractor":
        if not scene.attractors:
            raise ValueError("Select at least one attractor point for attractor grading.")
        value = min(1, min(math.dist(center, p) for p in scene.attractors) / config.attractor_radius)
    else:
        return 1.0
    return 1 - config.gradient_strength * (1 - max(0, min(1, value)))


def generate(scene, config=None, cancel=None):
    config = config or Config()
    config.validate()
    start = time.perf_counter()
    warnings = []
    face_paths = scene.face.paths()
    face_area = g.area(face_paths)
    if face_area <= 1e-6:
        raise ValueError("The face profile has zero area, an invalid winding direction, or open loops.")
    safe, protected = make_domain(scene, config)
    if not safe:
        raise ValueError("The border and keepouts cover the entire face. Reduce the border width or keepout expansion.")
    box = g.bounds(face_paths)
    cells = make_cells(box, config, scene.seeds, cancel)
    prepared = []
    protected_contours = [g.decode(path) for path in protected]
    for index, cell in enumerate(cells):
        if cancel and index % 30 == 0:
            cancel()
        center = g.centroid(cell)
        extra = 0.0
        if config.reinforcement and protected_contours:
            distance = min(g.nearest_on_path(center, path)[1] for path in protected_contours)
            extra = config.reinforcement * max(0, 1 - distance / config.reinforcement_distance)
        inset = config.web / 2 + 2 * config.tolerance if config.pattern != "pocket" else 0
        inset += extra / 2
        paths = g.offset([g.oriented(g.encode(cell))], -inset, config.tolerance)
        factor = opening_factor(center, box, scene, config)
        for path in paths:
            prepared.append((g.decode(path), center, factor))

    def render(scale):
        all_holes = []
        for index, (path, center, factor) in enumerate(prepared):
            if cancel and index % 40 == 0:
                cancel()
            size = scale * factor
            candidate = [g.oriented(g.encode([(center[0] + (x - center[0]) * size,
                                               center[1] + (y - center[1]) * size)
                                              for x, y in path]))]
            if not config.partial:
                outside = g.boolean(candidate, safe, g.pc.CT_DIFFERENCE)
                if g.area(outside) > 1e-6:
                    continue
            clipped = g.boolean(candidate, safe, g.pc.CT_INTERSECTION)
            # Morphological opening suppresses thin fragments. Intersecting after
            # dilation ensures no operation grows a cutter beyond its safe region.
            radius = max(config.fillet, config.min_width / 2)
            if radius > 0 and clipped:
                inner = g.offset(clipped, -radius, config.tolerance, True)
                rounded = g.offset(inner, radius, config.tolerance, True)
                clipped = g.boolean(rounded, clipped, g.pc.CT_INTERSECTION)
            for component in g.components(clipped):
                if g.area(component) >= max(config.min_area, 1e-6):
                    all_holes.append(component)
        return all_holes

    maximum = render(1.0)
    removed = sum(g.area(component) for component in maximum)
    maximum_percent = 100 * removed / face_area
    scale = 1.0
    holes = maximum
    if config.target_open > 0:
        if config.target_open > maximum_percent + 0.15:
            warnings.append(f"Target open area of {config.target_open:.1f}% exceeds the current limit of {maximum_percent:.1f}%"
                            ". Minimum web and border widths were kept. Increase spacing, reduce web thickness, or reduce keepouts.")
        elif config.target_open < maximum_percent - 0.1:
            lo, hi = 0.0, 1.0
            best = (abs(maximum_percent - config.target_open), holes, 1.0)
            for _ in range(11):
                middle = (lo + hi) / 2
                trial = render(middle)
                percent = 100 * sum(g.area(c) for c in trial) / face_area
                error = abs(percent - config.target_open)
                if error < best[0]:
                    best = error, trial, middle
                if percent < config.target_open:
                    lo = middle
                else:
                    hi = middle
            _, holes, scale = best
            if best[0] > 0.3:
                warnings.append("Minimum hole area or width filtering caused a jump in open area. The closest result to the target was selected.")
    removed = sum(g.area(component) for component in holes)
    if not holes:
        raise ValueError("No holes fit. Increase cell spacing, reduce web thickness, fillet radius, or minimum hole width, or allow boundary clipping.")
    segments = sum(len(path) for component in holes for path in component)
    if segments > 60000:
        raise ValueError(f"The sketch would contain {segments} segments, exceeding the limit of 60000. Increase the spacing or curve tolerance.")
    if segments > 15000:
        warnings.append(f"The sketch has about {segments} line segments. Enable arc merging or increase spacing for better Fusion performance.")
    if config.pattern == "pocket" and config.gradient != "none":
        warnings.append("In pocket mode, grading affects the size of each pocket as a whole. Use a lattice pattern for local grading.")
    return Result(holes=[[g.decode(p) for p in component] for component in holes],
                  safe_paths=[g.decode(p) for p in safe],
                  face_paths=[g.decode(p) for p in face_paths],
                  removed_area=removed, face_area=face_area,
                  open_percent=100 * removed / face_area,
                  candidates=len(cells), segments=segments,
                  elapsed=time.perf_counter() - start, warnings=warnings,
                  opening_scale=scale)
