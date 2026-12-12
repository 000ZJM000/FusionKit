"""Deterministic unit cells and bounded Voronoi diagrams; all coordinates in mm."""
import math
import random
from . import geometry as g

PATTERNS = ("hex", "triangle", "square", "diamond", "circle", "slot", "voronoi", "pocket")


def rotate(point, angle):
    c, s = math.cos(angle), math.sin(angle)
    return c * point[0] - s * point[1], s * point[0] + c * point[1]


def halfplane(poly, nx, ny, limit):
    out = []
    if not poly:
        return out
    previous = poly[-1]
    pd = previous[0] * nx + previous[1] * ny - limit
    for current in poly:
        cd = current[0] * nx + current[1] * ny - limit
        if (pd <= 1e-9) != (cd <= 1e-9):
            t = pd / (pd - cd)
            out.append((previous[0] + t * (current[0] - previous[0]),
                        previous[1] + t * (current[1] - previous[1])))
        if cd <= 1e-9:
            out.append(current)
        previous, pd = current, cd
    return out


def voronoi(seeds, box, cancel=None):
    x0, y0, x1, y1 = box
    result = []
    for index, site in enumerate(seeds):
        if cancel and index % 20 == 0:
            cancel()
        cell = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        neighbors = sorted(((math.dist(site, other), other) for j, other in enumerate(seeds)
                            if j != index), key=lambda item: item[0])
        for distance, other in neighbors:
            if not cell:
                break
            radius = max(math.dist(site, vertex) for vertex in cell)
            if distance > 2 * radius + 1e-8:
                break
            nx, ny = other[0] - site[0], other[1] - site[1]
            limit = (other[0] ** 2 + other[1] ** 2 - site[0] ** 2 - site[1] ** 2) / 2
            cell = halfplane(cell, nx, ny, limit)
        if len(cell) >= 3:
            result.append(cell)
    return result


def make_cells(box, config, custom_seeds=(), cancel=None):
    """Spacing is center pitch; density multiplier scales cell count per unit area."""
    angle = math.radians(config.angle + (45 if config.pattern == "diamond" else 0))
    pitch = config.pitch / math.sqrt(config.density)
    x0, y0, x1, y1 = box
    origin = ((x0 + x1) / 2 + config.offset_x, (y0 + y1) / 2 + config.offset_y)

    def local(point):
        return rotate((point[0] - origin[0], point[1] - origin[1]), -angle)

    def world(point):
        x, y = rotate(point, angle)
        return x + origin[0], y + origin[1]

    corners = [local(p) for p in ((x0, y0), (x0, y1), (x1, y0), (x1, y1))]
    lx0, ly0 = min(p[0] for p in corners), min(p[1] for p in corners)
    lx1, ly1 = max(p[0] for p in corners), max(p[1] for p in corners)
    pattern = config.pattern
    if pattern == "pocket":
        return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]
    if pattern == "voronoi":
        rng = random.Random(config.seed)
        vbox = (lx0 - pitch, ly0 - pitch, lx1 + pitch, ly1 + pitch)
        if custom_seeds:
            seeds = [local(p) for p in custom_seeds]
        else:
            count_x = math.ceil((vbox[2] - vbox[0]) / pitch)
            count_y = math.ceil((vbox[3] - vbox[1]) / pitch)
            if count_x * count_y > min(config.max_cells, 1200):
                raise ValueError("The Voronoi site count exceeds the limit of 1200. Increase spacing or reduce density.")
            seeds = [(vbox[0] + (i + 0.5 + rng.uniform(-0.42, 0.42)) * pitch,
                      vbox[1] + (j + 0.5 + rng.uniform(-0.42, 0.42)) * pitch)
                     for i in range(count_x) for j in range(count_y)]
        seeds = list(dict.fromkeys((round(x, 7), round(y, 7)) for x, y in seeds))
        if not 2 <= len(seeds) <= min(config.max_cells, 1200):
            raise ValueError("Voronoi requires 2–1200 distinct sites.")
        for _ in range(config.relaxation):
            cells = voronoi(seeds, vbox, cancel)
            # Custom sites remain exactly where the user put them.
            if custom_seeds:
                break
            seeds = [g.centroid(cell) for cell in cells]
        return [[world(p) for p in cell] for cell in voronoi(seeds, vbox, cancel)]

    step_x, step_y = pitch, pitch
    if pattern in ("hex", "circle"):
        step_y = pitch * math.sqrt(3) / 2
    elif pattern == "triangle":
        step_y = pitch * math.sqrt(3) / 2
    elif pattern == "slot":
        step_x = pitch * config.aspect
    ix0, ix1 = math.floor(lx0 / step_x) - 2, math.ceil(lx1 / step_x) + 2
    iy0, iy1 = math.floor(ly0 / step_y) - 2, math.ceil(ly1 / step_y) + 2
    estimate = (ix1 - ix0 + 1) * (iy1 - iy0 + 1) * (2 if pattern == "triangle" else 1)
    if estimate > config.max_cells:
        raise ValueError(f"Estimated cell count of {estimate} exceeds the limit of {config.max_cells}. Increase spacing or reduce density.")
    result = []
    for j in range(iy0, iy1 + 1):
        if cancel:
            cancel()
        for i in range(ix0, ix1 + 1):
            x = i * step_x + (pitch / 2 if pattern in ("hex", "circle", "triangle") and j % 2 else 0)
            y = j * step_y
            if pattern == "hex":
                radius = pitch / math.sqrt(3)
                cell = [(x + radius * math.cos(math.radians(30 + k * 60)),
                         y + radius * math.sin(math.radians(30 + k * 60))) for k in range(6)]
            elif pattern == "circle":
                cell = g.decode(g.disk((x, y), pitch / 2, config.tolerance))
            elif pattern == "triangle":
                # Two equilateral triangles tile each parallelogram of the triangular grid.
                a, b = (x, y), (x + pitch, y)
                shift = pitch / 2 if j % 2 == 0 else -pitch / 2
                c, d = (x + shift, y + step_y), (x + shift + pitch, y + step_y)
                triangles = [(a, b, c), (b, d, c)] if shift > 0 else [(a, b, d), (a, d, c)]
                result.extend([[world(p) for p in tri] for tri in triangles])
                continue
            elif pattern == "slot":
                half_length = (config.aspect - 1) * pitch / 2
                cell = g.decode(g.stroke([(x - half_length, y), (x + half_length, y)],
                                         pitch / 2, config.tolerance)[0])
            else:
                cell = [(x - pitch / 2, y - pitch / 2), (x + pitch / 2, y - pitch / 2),
                        (x + pitch / 2, y + pitch / 2), (x - pitch / 2, y + pitch / 2)]
            result.append([world(p) for p in cell])
    return result
