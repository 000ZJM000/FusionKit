"""Compact polygon contours into lines and circular arcs without host dependencies."""
import math


def circle_through(a, b, c):
    # Translate to the first point to avoid cancellation at large coordinates.
    bx, by, cx, cy = b[0]-a[0], b[1]-a[1], c[0]-a[0], c[1]-a[1]
    determinant = 2 * (bx * cy - by * cx)
    if abs(determinant) < 1e-10:
        return None
    b2, c2 = bx*bx + by*by, cx*cx + cy*cy
    x = a[0] + (cy*b2 - by*c2) / determinant
    y = a[1] + (bx*c2 - cx*b2) / determinant
    return (x, y), math.hypot(x-a[0], y-a[1])


def compact_ring(path, tolerance=0.02, arcs=True):
    """Yield ('line', a, b), ('arc', a, mid, b), or ('circle', center, radius).

    Only genuinely co-circular runs are merged; this does not fit arbitrary splines.
    The resulting arc-to-chord error is bounded by the source sampling tolerance.
    """
    points = list(path)
    if len(points) < 3:
        return []
    fit_error = 0.00004  # integer quantisation, not the much looser CAD tolerance
    if arcs and len(points) >= 12:
        n = len(points)
        fitted = circle_through(points[0], points[n//3], points[2*n//3])
        if fitted:
            center, radius = fitted
            if all(abs(math.dist(p, center)-radius) <= fit_error for p in points):
                return [("circle", center, radius)]
    points.append(points[0])
    result = []
    index = 0
    while index < len(points)-1:
        best = None
        if arcs and index + 3 < len(points):
            fitted = circle_through(*points[index:index+3])
            if fitted and fitted[1] > tolerance / 2:
                center, radius = fitted
                previous_angle = math.atan2(points[index][1]-center[1], points[index][0]-center[0])
                sweep, direction = 0.0, 0
                for end in range(index+1, len(points)):
                    p = points[end]
                    if abs(math.dist(p, center)-radius) > fit_error:
                        break
                    angle = math.atan2(p[1]-center[1], p[0]-center[0])
                    delta = (angle - previous_angle + math.pi) % (2*math.pi) - math.pi
                    if abs(delta) < 1e-8 or (direction and delta*direction <= 0):
                        break
                    if radius * (1-math.cos(delta/2)) > tolerance * 1.1 + fit_error:
                        break
                    direction = 1 if delta > 0 else -1
                    sweep += delta
                    if abs(sweep) > math.pi + 1e-6:
                        break
                    previous_angle = angle
                    if end >= index+3:
                        best = end
        if best is not None:
            result.append(("arc", points[index], points[(index+best)//2], points[best]))
            index = best
        else:
            end = index+1
            # Collapse collinear vertices, with an absolute CAD-safe error bound.
            while end+1 < len(points):
                a, b, c = points[index], points[end], points[end+1]
                dx, dy = c[0]-a[0], c[1]-a[1]
                length = math.hypot(dx, dy)
                if length < 1e-8:
                    break
                deviation = abs((b[0]-a[0])*dy - (b[1]-a[1])*dx) / length
                forward = (b[0]-a[0])*(c[0]-b[0]) + (b[1]-a[1])*(c[1]-b[1]) >= 0
                if deviation > 0.00002 or not forward:
                    break
                end += 1
            result.append(("line", points[index], points[end]))
            index = end
    return result
