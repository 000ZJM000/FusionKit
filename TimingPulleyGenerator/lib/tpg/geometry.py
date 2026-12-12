# -*- coding: utf-8 -*-
"""Pure Python geometry tools and the legacy HTD nominal model. Units are mm and degrees.

The HTD construction uses a root arc, tangent straight flanks, and tip fillets tangent to the outside circle.
Rp=p*z/(2*pi), Ro=Rp-u, and the root lies at Ro-hg. Solve the flank angle from
the groove opening half-width or use an explicit angle. Reject infeasible constraints.

This nominal model covers reference dimensions and tangency, with full ISO 13050 profile and meshing validation outside its scope.
See gt.py for the manufacturer belt teeth and the theoretical GT rolling envelope.
"""

import concurrent.futures
import math
import os

_TOL = 1e-12

# ---------------------------------------------------------------------------
# Legacy HTD nominal dimensions (mm). Some 3M–20M values come from JB/T 7512.2-1994.
# 2M uses existing engineering reference values. Root and flank shapes are nominal.
# ---------------------------------------------------------------------------

HTD_SPECS = {
    2.0:  {'u': 0.2540, 'hg': 0.76, 'rb': 0.53, 'rf': 0.35, 's': 1.12, 'hb': 0.76, 'r_bt': 0.53, 'r_bf': 0.35, 'rt': 0.15, 'beta': 7.0},
    3.0:  {'u': 0.3810, 'hg': 1.28, 'rb': 0.91, 'rf': 0.60, 's': 1.90, 'hb': 1.17, 'r_bt': 0.81, 'r_bf': 0.55, 'rt': 0.30, 'beta': 7.0},
    5.0:  {'u': 0.5720, 'hg': 2.16, 'rb': 1.56, 'rf': 1.00, 's': 3.25, 'hb': 2.06, 'r_bt': 1.46, 'r_bf': 0.90, 'rt': 0.50, 'beta': 7.0},
    8.0:  {'u': 0.6860, 'hg': 3.54, 'rb': 2.57, 'rf': 1.60, 's': 5.35, 'hb': 3.36, 'r_bt': 2.46, 'r_bf': 1.50, 'rt': 0.80, 'beta': 7.0},
    14.0: {'u': 1.3970, 'hg': 6.20, 'rb': 4.65, 'rf': 3.00, 's': 9.80, 'hb': 6.02, 'r_bt': 4.50, 'r_bf': 2.80, 'rt': 1.40, 'beta': 7.0},
    20.0: {'u': 2.1600, 'hg': 8.60, 'rb': 6.84, 'rf': 4.50, 's': 14.80, 'hb': 8.40, 'r_bt': 6.64, 'r_bf': 4.20, 'rt': 2.00, 'beta': 7.0},
}

# Normalize 5M dimensions to scale a custom pitch proportionally.
HTD_RATIOS = {
    'u': 0.5720 / 5.0,    # ~0.1144
    'hg': 2.16 / 5.0,     # ~0.4320
    'rb': 1.56 / 5.0,     # ~0.3120
    'rf': 1.00 / 5.0,     # ~0.2000
    's': 3.25 / 5.0,      # ~0.6500
    'hb': 2.06 / 5.0,     # ~0.4120
    'r_bt': 1.46 / 5.0,   # ~0.2920
    'r_bf': 0.90 / 5.0,   # ~0.1800
    'rt': 0.50 / 5.0,     # 0.10, recommended tip fillet ratio (0.10 * p).
    'beta': 7.0,
}

# Global parameter defaults retained for UI compatibility.
HTD = {
    'r_bt': HTD_RATIOS['rb'],       # Groove root radius ratio (rb/p).
    'hb': HTD_RATIOS['hg'],         # Groove depth ratio (hg/p).
    'theta_deg': 14.0,              # Reference groove profile angle 2β (JB/T 7512.2: 14°).
    'clearance': 0.0,               # Default extra clearance per side (× p).
    'min_clearance': 0.0,           # Minimum extra clearance.
    'od_drop': HTD_RATIOS['u'] * 2, # Outside diameter reduction ratio (2u/p).
    'r_tip': HTD_RATIOS['rt'],      # Tooth tip fillet ratio (rt/p).
}

_SAMPLES = 192


def get_htd_spec(pitch):
    """Look up legacy HTD dimensions. A custom pitch scales the 5M reference size.

    For 3M–20M nominal dimensions, see JB/T 7512.2-1994 Table 1.
    2M and custom pitches are outside the table, and ISO 13050:2022 defines H profiles by tooth-count bands.
    """
    for std_p, sp in HTD_SPECS.items():
        if abs(pitch - std_p) < 1e-4:
            return dict(sp)
    return {k: (v if k == 'beta' else v * pitch)
            for k, v in HTD_RATIOS.items()}


# ---------------------------------------------------------------------------
# Vector helpers
# ---------------------------------------------------------------------------

def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1])


def _scale(a, s):
    return (a[0] * s, a[1] * s)


def _len(a):
    return math.hypot(a[0], a[1])


def _norm(a):
    n = _len(a)
    if n < _TOL:
        raise ValueError('Zero-length vector')
    return (a[0] / n, a[1] / n)


def _angle_of(v):
    return math.atan2(v[1], v[0])


def _rot(pt, ang):
    c, s = math.cos(ang), math.sin(ang)
    return (pt[0] * c - pt[1] * s, pt[0] * s + pt[1] * c)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

class GrooveResult(object):
    """Groove solution result."""

    __slots__ = (
        'ok', 'message', 'warnings',
        # Inputs
        'pitch', 'teeth', 'clearance', 'r_bt_ratio', 'theta_deg', 'od_drop',
        'hb_ratio', 'r_tip',
        # Derived dimensions
        'pitch_radius', 'outer_radius', 'pitch_angle',
        'r_bt', 'r_bf', 'hb', 'h_pd', 'belt_half_width', 'belt_tip_lowest',
        'groove_lowest', 'groove_depth', 'groove_half_width', 'tip_width',
        # Exact arcs and lines
        'bottom_arc', 'flank_arc', 'bottom_center', 'flank_center',
        'bottom_arc_right', 'bottom_arc_left', 'bottom_center_right', 'bottom_center_left',
        'contact_right', 'contact_left', 'exit_right', 'exit_left',
        'line_right', 'line_left',
        # Tooth tip fillets
        'tip_fillet_arc', 'tip_fillet_arc_right', 'tip_fillet_arc_left',
        'tip_fillet_center', 'tip_fillet_center_right', 'tip_fillet_center_left',
        'tip_out_right', 'tip_out_left',
        'tip_flank_right', 'tip_flank_left',
        # Profile samples
        'belt_points', 'belt',
        # Additional parameters
        'tip_fillet', 'target_plane', 'center_point', 'has_flank', 'is_auto_theta',
        # Theoretical sharp corner and nominal groove width before filleting, for CAD measurements.
        'theoretical_sharp_right', 'theoretical_sharp_left', 'theoretical_slot_width',
    )

    def __init__(self, **kw):
        for k in self.__slots__:
            setattr(self, k, kw.get(k, None))
        if self.warnings is None:
            self.warnings = []

    @property
    def pitch_diameter(self):
        return 2.0 * self.pitch_radius

    @property
    def outer_diameter(self):
        return 2.0 * self.outer_radius

    @property
    def root_diameter(self):
        """Root diameter through the lowest point of the groove."""
        return 2.0 * self.groove_lowest

    def as_dict(self):
        return {
            'ok': self.ok,
            'message': self.message,
            'warnings': list(self.warnings),
            'pitch': self.pitch,
            'teeth': self.teeth,
            'clearance': self.clearance,
            'theta_deg': self.theta_deg,
            'pitch_diameter': self.pitch_diameter,
            'outer_diameter': self.outer_diameter,
            'root_diameter': self.root_diameter,
            'r_bt': self.r_bt,
            'r_bf': self.r_bf,
            'r_tip': self.r_tip,
            'tip_fillet': self.tip_fillet if getattr(self, 'tip_fillet', None) is not None else self.r_tip,
            'groove_depth': self.groove_depth,
            'groove_width': 2.0 * self.groove_half_width,
            'tip_width': self.tip_width,
        }


class Arc(object):
    """Circular arc with start → mid → end in traversal order for the Fusion
    sketchArcs.addByThreePoints(start, mid, end)."""

    __slots__ = ('center', 'radius', 'start', 'end', 'mid',
                 'start_ang', 'end_ang', 'is_ccw', 'name')

    def __init__(self, center, radius, start, end, mid,
                 start_ang, end_ang, is_ccw, name=''):
        self.center = center
        self.radius = radius
        self.start = start
        self.end = end
        self.mid = mid
        self.start_ang = start_ang
        self.end_ang = end_ang
        self.is_ccw = is_ccw
        self.name = name

    @property
    def sweep(self):
        if self.is_ccw:
            return (self.end_ang - self.start_ang) % (2.0 * math.pi)
        else:
            return (self.start_ang - self.end_ang) % (2.0 * math.pi)

    @property
    def sweep_deg(self):
        return math.degrees(self.sweep)

    def __repr__(self):
        return '<Arc {0} r={1:.4f} c=({2:.4f},{3:.4f}) {4:.2f}deg>'.format(
            self.name or '-', self.radius, self.center[0], self.center[1],
            self.sweep_deg)


class Line(object):
    """Straight segment with start → end in traversal order for the Fusion
    sketchLines.addByTwoPoints(start, end)."""

    __slots__ = ('start', 'end', 'name')

    def __init__(self, start, end, name=''):
        self.start = start
        self.end = end
        self.name = name

    @property
    def length(self):
        return _len(_sub(self.end, self.start))

    def __repr__(self):
        return '<Line {0} ({1:.4f},{2:.4f})->({3:.4f},{4:.4f}) len={5:.4f}>'.format(
            self.name or '-', self.start[0], self.start[1],
            self.end[0], self.end[1], self.length)


# ---------------------------------------------------------------------------
# Legacy belt tooth reference dimensions and illustrative sampling.
# ---------------------------------------------------------------------------

def solve_belt_tooth(pitch, r_bt_ratio=None, flank_angle_deg=None):
    """Calculate belt tooth dimensions for the matching size."""
    spec = get_htd_spec(pitch)
    r_bt = spec['r_bt'] if r_bt_ratio is None else r_bt_ratio * pitch
    r_bf = spec['r_bf']
    hb = spec['hb']
    theta = math.radians(HTD['theta_deg'] if flank_angle_deg is None
                         else flank_angle_deg)

    cx = spec['s'] / 2.0
    cz = -hb + r_bt
    h_pd = hb - r_bt
    tip_center = (0.0, -h_pd)
    contact = (r_bt * math.sin(theta), -h_pd + r_bt * (1.0 - math.cos(theta)))

    return {
        'r_bt': r_bt,
        'r_bf': r_bf,
        'hb': hb,
        'theta': theta,
        'cx': cx,
        'cz': cz,
        'h_pd': h_pd,
        'tip_center': tip_center,
        'flank_center': (cx, cz),
        'contact': contact,
        'tip_lowest_z': -hb,
        'half_width': cx,
    }


def belt_tooth_points(pitch, samples=None, r_bt_ratio=None,
                      flank_angle_deg=None):
    """Sample belt tooth points in local coordinates."""
    belt = solve_belt_tooth(pitch, r_bt_ratio, flank_angle_deg)
    n = samples or _SAMPLES
    n_side = max(10, n // 3)
    n_tip = max(16, n - 2 * n_side)

    r_bt = belt['r_bt']
    hb = belt['hb']
    cx = belt['cx']

    pts = []
    # Right flank from the pitch line to the tip.
    for i in range(n_side + 1):
        t = i / float(n_side)
        pts.append((cx * (1.0 - t * 0.3), -hb * 0.6 * t))
    # Semicircular tooth tip.
    for i in range(1, n_tip + 1):
        ang = -math.pi * 0.2 - math.pi * 0.6 * (i / float(n_tip))
        pts.append((r_bt * math.cos(ang), -hb + r_bt * (1.0 + math.sin(ang))))
    # Left flank back to the pitch line.
    for i in range(1, n_side + 1):
        t = i / float(n_side)
        pts.append((-cx * (0.7 + t * 0.3), -hb * 0.6 * (1.0 - t)))

    return pts, belt


def offset_points(pts, distance, ref=None):
    """Approximate an equidistant offset of sampled points for preview."""
    n = len(pts)
    if ref is None:
        ref = min(pts, key=lambda p: p[1])
    out = []
    for i in range(n):
        if i == 0:
            tx = pts[1][0] - pts[0][0]
            ty = pts[1][1] - pts[0][1]
        elif i == n - 1:
            tx = pts[n - 1][0] - pts[n - 2][0]
            ty = pts[n - 1][1] - pts[n - 2][1]
        else:
            tx = pts[i + 1][0] - pts[i - 1][0]
            ty = pts[i + 1][1] - pts[i - 1][1]
        L = math.hypot(tx, ty)
        if L < _TOL:
            out.append(pts[i])
            continue
        nx, ny = ty / L, -tx / L
        if nx * (pts[i][0] - ref[0]) + ny * (pts[i][1] - ref[1]) < 0:
            nx, ny = -nx, -ny
        out.append((pts[i][0] + distance * nx, pts[i][1] + distance * ny))
    return out



# ---------------------------------------------------------------------------
# Solve tangency geometry
# ---------------------------------------------------------------------------

def _minor_arc_mid(center, radius, ang_s, ang_e):
    """Find the midpoint and direction of the minor arc from ang_s to ang_e.

    (ang_e - ang_s) % 2π always gives the CCW sweep. When the short arc is CW,
    this returns the long sweep, placing the midpoint on the wrong side.
    Choose the shorter sweep before calculating the midpoint.

    Return (mid_point, is_ccw).
    """
    sw_ccw = (ang_e - ang_s) % (2.0 * math.pi)
    if sw_ccw <= math.pi:          # CCW is shorter.
        sw = sw_ccw
        mid_ang = ang_s + sw / 2.0
        is_ccw = True
    else:                          # CW is shorter.
        sw = 2.0 * math.pi - sw_ccw
        mid_ang = ang_s - sw / 2.0
        is_ccw = False
    mid = (center[0] + radius * math.cos(mid_ang),
           center[1] + radius * math.sin(mid_ang))
    return mid, is_ccw


def _circle_intersect(c0, r0, c1, r1):
    """Return the intersections of circles (c0, r0) and (c1, r1)."""
    d = _sub(c1, c0)
    dist = _len(d)
    if dist < _TOL:
        return []
    if dist > r0 + r1 + 1e-9 or dist < abs(r0 - r1) - 1e-9:
        return []
    a = (r0 * r0 - r1 * r1 + dist * dist) / (2.0 * dist)
    h2 = max(0.0, r0 * r0 - a * a)
    h = math.sqrt(h2)
    u = _scale(d, 1.0 / dist)
    base = _add(c0, _scale(u, a))
    if h < 1e-12:
        return [base]
    perp = (-u[1], u[0])
    return [_add(base, _scale(perp, h)), _sub(base, _scale(perp, h))]


def solve_beta_for_groove(Ro, hg, rb, rt, half_s):
    """Solve flank angle beta from nominal groove width s (half_s = s / 2):
    - The fillet-to-flank tangent P_line is at x = half_s (1.90 mm groove width for 3M).
    - The root arc is tangent to the flank at P_bot.
    - The tip fillet is internally tangent to Ro and tangent to the flank at P_line.
    - The root low point is Ro - hg, without another tangency constraint to the root circle.
    """
    Cby = (Ro - hg) + rb
    if rt == 0.0:
        y_sharp = math.sqrt(max(0.0, Ro * Ro - half_s * half_s))
        A = half_s
        B = -(y_sharp - Cby)
        R_AB = math.hypot(A, B)
        if R_AB < rb:
            raise ValueError('The groove opening, depth, and root radius cannot form tangent flanks.')
        phi = math.atan2(B, A)
        arg = max(-1.0, min(1.0, rb / R_AB))
        return phi + math.acos(arg)

    R_ctr = Ro - rt

    def f(b):
        sin_b = math.sin(b)
        cos_b = math.cos(b)
        K = rb + rt - Cby * sin_b
        if R_ctr <= abs(K):
            return -1.0
        v = math.sqrt(R_ctr * R_ctr - K * K)
        xct = K * cos_b + v * sin_b
        px = xct - rt * cos_b
        return px - half_s

    low = 0.0
    high = math.pi / 2.0 - 1e-9
    f_low = f(low)
    f_high = f(high)
    if abs(f_low) < 1e-12:
        return low
    if abs(f_high) < 1e-12:
        return high
    if f_low * f_high > 0:
        raise ValueError('No valid angle satisfies the groove width and tangency constraints.')
    for _ in range(50):
        mid = (low + high) * 0.5
        f_mid = f(mid)
        if abs(f_mid) < 1e-12 or (high - low) < 1e-12:
            return mid
        if f_low * f_mid < 0:
            high = mid
            f_high = f_mid
        else:
            low = mid
            f_low = f_mid
    return (low + high) * 0.5


def groove_arcs(result):
    """Solve the dimension-constrained outline of one groove using common external tangents:
    - Groove depth hg: from outside point (0, Ro) to root low point (0, ybot), where ybot = Ro - hg.
    - Groove root arc: radius rb, center Cb = (0, ybot + rb).
    - Flank: normal angled β to Y and tangent to the root arc at P_bot_r or P_bot_l.
    - Tip fillet: radius rt, tangent to the flank on the material side and internally tangent to Ro.
    - Flank segment: positive length from P_line to P_bot, meeting nominal width s.
    - All joins from the outside arc through the fillet and flank to the root arc are G1 continuous.
    """
    if not result.ok:
        raise ValueError('Could not solve the groove: {0}'.format(result.message))

    Ro = result.outer_radius
    hg = result.groove_depth
    rb = result.r_bt
    half_s = getattr(result, 'groove_half_width', None)

    rt = getattr(result, 'r_tip', None)
    if rt is None:
        rt = getattr(result, 'tip_fillet', 0.0) or 0.0
    rt = float(rt)

    # Solve beta from nominal groove width s to put the fillet tangent at the required opening (1.90 mm for 3M).
    # Use a fixed angle only if one has been explicitly specified.
    is_auto = getattr(result, 'is_auto_theta', False) or getattr(result, 'theta_deg', None) is None
    explicit_theta = getattr(result, 'theta_deg', None)
    if (not is_auto) and explicit_theta is not None:
        beta = math.radians(explicit_theta / 2.0)
    elif half_s is not None:
        beta = solve_beta_for_groove(Ro, hg, rb, rt, half_s)
        result.theta_deg = math.degrees(beta) * 2.0
    else:
        raise ValueError('A groove opening width is required to solve the flank angle.')

    if not 0.0 < beta < math.pi / 2.0:
        raise ValueError('Tangency requires a flank half-angle between 0° and 90°.')

    ybot = Ro - hg
    P_bot = (0.0, ybot)
    Cby = ybot + rb
    Cb = (0.0, Cby)

    cos_b = math.cos(beta)
    sin_b = math.sin(beta)

    # Root arc tangent points with outward normal (cos_b, -sin_b).
    P_bot_r = (rb * cos_b, Cby - rb * sin_b)
    P_bot_l = (-rb * cos_b, Cby - rb * sin_b)

    # Root arc from P_bot_r through (0, ybot) to P_bot_l, clockwise by π - 2β.
    ang_b_s = -beta
    ang_b_e = -math.pi + beta
    arc_bottom = Arc(center=Cb, radius=rb, start=P_bot_r, end=P_bot_l, mid=P_bot,
                     start_ang=ang_b_s, end_ang=ang_b_e, is_ccw=False, name='Root Arc')

    # Split the root arc at its lowest point to create a sketch vertex for dimensioning.
    # Right root arc from P_bot_r to P_bot, clockwise from -beta to -pi/2.
    ang_s_r = -beta
    ang_e_r = -math.pi / 2.0
    mid_ang_r = (ang_s_r + ang_e_r) / 2.0
    mid_r = (Cb[0] + rb * math.cos(mid_ang_r), Cb[1] + rb * math.sin(mid_ang_r))
    arc_bottom_right = Arc(center=Cb, radius=rb, start=P_bot_r, end=P_bot, mid=mid_r,
                           start_ang=ang_s_r, end_ang=ang_e_r, is_ccw=False, name='Right Root Arc')

    # Left root arc from P_bot to P_bot_l, clockwise from -pi/2 to -pi + beta.
    ang_s_l = -math.pi / 2.0
    ang_e_l = -math.pi + beta
    mid_ang_l = (ang_s_l + ang_e_l) / 2.0
    mid_l = (Cb[0] + rb * math.cos(mid_ang_l), Cb[1] + rb * math.sin(mid_ang_l))
    arc_bottom_left = Arc(center=Cb, radius=rb, start=P_bot, end=P_bot_l, mid=mid_l,
                          start_ang=ang_s_l, end_ang=ang_e_l, is_ccw=False, name='Left Root Arc')

    # Theoretical intersections of the flanks with the outside circle before filleting.
    K_sharp = rb - Cby * sin_b
    disc_sharp = Ro * Ro - K_sharp * K_sharp
    if disc_sharp < 0:
        raise ValueError('The groove extends beyond the outside circle.')
    v_sharp = math.sqrt(disc_sharp)
    x_sharp = K_sharp * cos_b + v_sharp * sin_b
    y_sharp = -K_sharp * sin_b + v_sharp * cos_b
    P_sharp_r = (x_sharp, y_sharp)
    P_sharp_l = (-x_sharp, y_sharp)

    # Solve tip fillet tangency to the outside circle and flank analytically.
    rt_used = rt
    if rt > 0.0:
        R_ctr = Ro - rt
        K = rb + rt - Cby * sin_b
        disc = R_ctr * R_ctr - K * K
        if R_ctr <= 0 or disc <= 0:
            raise ValueError('The requested fillet radius cannot be tangent to both the outside circle and the flank.')
        if math.sqrt(disc) <= Cby * cos_b + 1e-9:
            raise ValueError('The requested fillet radius removes the flank segment. Reduce the radius or adjust the groove dimensions.')

    if rt > 0.0:
        R_ctr = Ro - rt_used
        K = rb + rt_used - Cby * sin_b
        v = math.sqrt(max(0.0, R_ctr * R_ctr - K * K))
        xct = K * cos_b + v * sin_b
        yct = -K * sin_b + v * cos_b

        Ct_r = (xct, yct)
        Ct_l = (-xct, yct)

        P_line_r = (xct - rt_used * cos_b, yct + rt_used * sin_b)
        P_line_l = (-P_line_r[0], P_line_r[1])

        P_out_r = (xct * Ro / R_ctr, yct * Ro / R_ctr)
        P_out_l = (-P_out_r[0], P_out_r[1])

        # Right tip fillet from outside tangent P_out_r to flank tangent P_line_r, CCW.
        phi_out_r = math.atan2(yct, xct)
        phi_line_r = math.pi - beta
        sw_fr = (phi_line_r - phi_out_r) % (2.0 * math.pi)
        mid_fr_ang = phi_out_r + sw_fr / 2.0
        mid_fr = (xct + rt_used * math.cos(mid_fr_ang), yct + rt_used * math.sin(mid_fr_ang))
        arc_fillet_r = Arc(center=Ct_r, radius=rt_used, start=P_out_r, end=P_line_r, mid=mid_fr,
                           start_ang=phi_out_r, end_ang=phi_line_r, is_ccw=True, name='Right Tip Fillet')

        # Left tip fillet from flank tangent P_line_l to outside tangent P_out_l, CCW.
        phi_line_l = beta
        phi_out_l = math.pi - phi_out_r
        sw_fl = (phi_out_l - phi_line_l) % (2.0 * math.pi)
        mid_fl_ang = phi_line_l + sw_fl / 2.0
        mid_fl = (-xct + rt_used * math.cos(mid_fl_ang), yct + rt_used * math.sin(mid_fl_ang))
        arc_fillet_l = Arc(center=Ct_l, radius=rt_used, start=P_line_l, end=P_out_l, mid=mid_fl,
                           start_ang=phi_line_l, end_ang=phi_out_l, is_ccw=True, name='Left Tip Fillet')
    else:
        rt_used = 0.0
        P_out_r = P_sharp_r
        P_out_l = P_sharp_l
        P_line_r = P_sharp_r
        P_line_l = P_sharp_l
        arc_fillet_r = None
        arc_fillet_l = None
        Ct_r = P_sharp_r
        Ct_l = P_sharp_l

    result.r_tip = rt_used
    result.tip_fillet = rt_used

    line_right = Line(start=P_line_r, end=P_bot_r, name='Right Flank')
    line_left = Line(start=P_bot_l, end=P_line_l, name='Left Flank')
    side_length = ((P_line_r[0] - P_bot_r[0]) * sin_b +
                   (P_line_r[1] - P_bot_r[1]) * cos_b)
    if side_length <= 1e-9:
        raise ValueError('The tangent flank segments must have positive length.')

    # Return key points and fillet arcs together in pts.
    pts = (P_out_r, P_out_l, P_bot_r, P_bot_l,
           P_out_r, P_out_l, P_line_r, P_line_l,
           arc_fillet_r, arc_fillet_l, line_left,
           P_sharp_r, P_sharp_l,
           arc_bottom_right, arc_bottom_left, Cb, Cb, P_bot)

    return arc_bottom, line_right, line_left, pts


# ---------------------------------------------------------------------------
# Main groove solver
# ---------------------------------------------------------------------------

def solve_groove(pitch, teeth, clearance=None, r_bt_ratio=None,
                 flank_angle_deg=None, od_drop=None, samples=None,
                 depth_ratio=None, tip_fillet=None, r_tip=None):
    """Solve the legacy HTD nominal geometry constraints."""
    warnings = ['The legacy HTD model uses nominal dimensions and analytic tangency. Full ISO 13050 profiles and tolerances are outside its scope.']

    # Validate inputs.
    try:
        if isinstance(pitch, bool) or isinstance(teeth, bool):
            raise ValueError()
        pitch = float(pitch)
        teeth_value = float(teeth)
        if not math.isfinite(pitch) or not math.isfinite(teeth_value):
            raise ValueError()
        z = int(teeth_value)
    except (TypeError, ValueError, OverflowError):
        return GrooveResult(ok=False, message='Pitch and tooth count must be finite and tooth count must be an integer.')
    if pitch <= 0:
        return GrooveResult(ok=False, message='Pitch must be greater than zero.')
    if teeth_value != z:
        return GrooveResult(ok=False, message='Tooth count must be an integer.')
    if z < 3:
        return GrooveResult(ok=False, message='At least 3 teeth are required.')

    values = {'Clearance': clearance, 'Groove root radius ratio': r_bt_ratio,
              'Groove profile angle': flank_angle_deg, 'Outside diameter reduction': od_drop,
              'Groove depth ratio': depth_ratio, 'Fillet radius': tip_fillet,
              'Tooth tip fillet radius': r_tip, 'Sample count': samples}
    for label, value in values.items():
        if value is not None:
            try:
                finite = math.isfinite(value)
            except (TypeError, ValueError, OverflowError):
                finite = False
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not finite:
                return GrooveResult(ok=False, message=label + ' must be finite.')
    if r_bt_ratio is not None and r_bt_ratio <= 0:
        return GrooveResult(ok=False, message='Groove root radius ratio must be positive.')
    if depth_ratio is not None and depth_ratio <= 0:
        return GrooveResult(ok=False, message='Groove depth ratio must be positive.')
    if flank_angle_deg is not None and not 0 < flank_angle_deg < 180:
        return GrooveResult(ok=False, message='Groove profile angle must be greater than 0° and less than 180°.')
    if samples is not None and (int(samples) != samples or samples < 3):
        return GrooveResult(ok=False, message='Sample count must be an integer of at least 3.')
    if samples is not None:
        samples = int(samples)
    if r_tip is not None and tip_fillet is not None and r_tip != tip_fillet:
        return GrooveResult(ok=False, message='r_tip and tip_fillet must agree when both are specified.')

    if pitch not in (3.0, 5.0, 8.0, 14.0, 20.0):
        warnings.append('This pitch is outside JB/T 7512.2-1994 Table 1 and uses engineering reference dimensions.')

    spec = get_htd_spec(pitch)

    if clearance is None:
        c = HTD['clearance'] * pitch
    else:
        c = float(clearance)
    if c < 0:
        return GrooveResult(ok=False, message='Clearance must be nonnegative.')

    # Calculate outside diameter reduction and outside radius.
    if od_drop is not None:
        if od_drop < 0:
            return GrooveResult(ok=False, message='Outside diameter reduction ratio must be nonnegative.')
        u = float(od_drop) / 2.0
    else:
        u = spec['u']

    pitch_radius = pitch * z / (2.0 * math.pi)
    pitch_angle = 2.0 * math.pi / z
    outer_radius = pitch_radius - u

    if not math.isfinite(outer_radius):
        return GrooveResult(ok=False, message='Input dimensions exceed the finite floating-point range.')

    if outer_radius <= 0:
        return GrooveResult(
            ok=False,
            message='Outside radius is negative. {0} teeth are too few (pitch radius {1:.4f} mm, outside diameter reduction {2:.4f} mm).'
                    .format(z, pitch_radius, u * 2.0))

    # Groove depth and opening width.
    if depth_ratio is not None and depth_ratio > 0:
        hg = depth_ratio * pitch + c
    else:
        hg = spec['hg'] + c

    # Groove root and flank radii.
    if r_bt_ratio is not None and r_bt_ratio > 0:
        rb = r_bt_ratio * pitch + c
    else:
        rb = spec['rb'] + c
    rf = spec.get('rf', spec['rb'])

    # If groove angle 2β is omitted, solve the flank angle from nominal groove width.
    is_auto_theta = (flank_angle_deg is None)
    theta_deg = flank_angle_deg if flank_angle_deg is not None else spec.get('beta', 7.0) * 2.0

    # Tooth tip fillet radius rt.
    if r_tip is not None:
        rt = float(r_tip)
    elif tip_fillet is not None:
        rt = float(tip_fillet)
    else:
        rt = float(spec['rt'])

    if rt < 0:
        return GrooveResult(ok=False, message='Tooth tip fillet radius must be nonnegative.')
    if rt > 0 and rt >= outer_radius:
        return GrooveResult(
            ok=False,
            message='Tooth tip fillet radius must be less than the pulley outside radius.')

    s = spec['s'] + 2.0 * c
    xe = s / 2.0

    if xe >= outer_radius:
        return GrooveResult(
            ok=False,
            message='Groove half-width {0:.4f} mm is at least the outside radius {1:.4f} mm. '
                    'Increase tooth count or reduce pitch.'.format(xe, outer_radius))

    # Check groove opening angle.
    half_slot_angle = math.asin(min(1.0, xe / outer_radius))
    slot_angle = 2.0 * half_slot_angle
    if slot_angle >= pitch_angle:
        return GrooveResult(
            ok=False,
            message='Groove opening angle {0:.2f}° is at least tooth pitch angle {1:.2f}°. '
                    'The openings consume the full circumference at {2} teeth.'.format(
                        math.degrees(slot_angle), math.degrees(pitch_angle), z))

    groove_lowest = outer_radius - hg
    if groove_lowest <= 0:
        return GrooveResult(
            ok=False,
            message='Groove root radius is negative ({0:.4f} mm). Increase tooth count or reduce groove depth.'
                    .format(groove_lowest))

    nominal_tip_width = outer_radius * (pitch_angle - slot_angle)
    if nominal_tip_width <= 0:
        return GrooveResult(
            ok=False,
            message='Tooth tip width is negative ({0:.4f} mm). Increase tooth count or reduce clearance.'.format(nominal_tip_width))

    belt_pts, belt = belt_tooth_points(pitch, samples, r_bt_ratio, flank_angle_deg)

    res = GrooveResult(
        ok=True,
        message='Geometry solved.',
        warnings=warnings,
        pitch=pitch,
        teeth=z,
        clearance=c,
        r_bt_ratio=(r_bt_ratio if r_bt_ratio is not None else spec['rb'] / pitch),
        theta_deg=theta_deg,
        is_auto_theta=is_auto_theta,
        od_drop=2.0 * u,
        hb_ratio=hg / pitch,
        r_tip=rt,
        tip_fillet=rt,
        pitch_radius=pitch_radius,
        outer_radius=outer_radius,
        pitch_angle=pitch_angle,
        r_bt=rb,
        r_bf=rf,
        hb=hg,
        h_pd=belt['h_pd'],
        belt_half_width=belt['half_width'],
        belt_tip_lowest=outer_radius - spec['hb'],
        groove_lowest=groove_lowest,
        groove_depth=hg,
        groove_half_width=xe,
        tip_width=nominal_tip_width,
        belt_points=belt_pts,
        belt=belt,
    )

    try:
        # Solve once, preserving specified dimensions. Reject an infeasible fillet radius.
        for attempt in range(1):
            bottom_arc, line_right, line_left, pts = groove_arcs(res)
            res.bottom_arc = bottom_arc
            res.line_right = line_right
            res.line_left = line_left
            res.flank_arc = None
            res.has_flank = (line_right is not None)
            res.bottom_center = bottom_arc.center
            res.flank_center = bottom_arc.center
            res.exit_right, res.exit_left = pts[0], pts[1]
            res.contact_right, res.contact_left = pts[2], pts[3]
            if len(pts) > 4:
                res.tip_out_right, res.tip_out_left = pts[4], pts[5]
                res.tip_flank_right, res.tip_flank_left = pts[6], pts[7]
                res.tip_fillet_arc_right = pts[8]
                res.tip_fillet_arc_left = pts[9]
                res.tip_fillet_arc = pts[8]
                if pts[8] is not None:
                    res.tip_fillet_center = pts[8].center
                    res.tip_fillet_center_right = pts[8].center
                if pts[9] is not None:
                    res.tip_fillet_center_left = pts[9].center

                # Calculate exact outside arc width with tip fillets.
                ang_out_r = math.atan2(res.tip_out_right[0], res.tip_out_right[1])
                sw_tip = pitch_angle - 2.0 * ang_out_r
                res.tip_width = outer_radius * sw_tip
                if res.tip_width <= 1e-9:
                    return GrooveResult(
                        ok=False,
                        message='The fillet leaves negative outside arc width. Reduce its radius or increase tooth count.')
            if len(pts) > 12:
                res.theoretical_sharp_right = pts[11]
                res.theoretical_sharp_left = pts[12]
                res.theoretical_slot_width = 2.0 * pts[11][0]
            if len(pts) > 16:
                res.bottom_arc_right = pts[13]
                res.bottom_arc_left = pts[14]
                res.bottom_center_right = pts[15]
                res.bottom_center_left = pts[16]
            break
    except ValueError as err:
        return GrooveResult(ok=False, message=str(err))

    return res


# ---------------------------------------------------------------------------
# Build the full profile
# ---------------------------------------------------------------------------

def _reverse_arc(arc):
    """Reverse the traversal direction of an arc."""
    sa, ea = arc.end_ang, arc.start_ang
    ccw = not arc.is_ccw
    if ccw:
        sweep = (ea - sa) % (2.0 * math.pi)
    else:
        sweep = -((sa - ea) % (2.0 * math.pi))
    mid_ang = sa + sweep / 2.0
    mid = (arc.center[0] + arc.radius * math.cos(mid_ang),
           arc.center[1] + arc.radius * math.sin(mid_ang))
    return Arc(center=arc.center, radius=arc.radius,
               start=arc.end, end=arc.start, mid=mid,
               start_ang=sa, end_ang=ea, is_ccw=ccw, name=arc.name)


def _rotate_arc(arc, ang):
    return Arc(center=_rot(arc.center, ang),
               radius=arc.radius,
               start=_rot(arc.start, ang),
               end=_rot(arc.end, ang),
               mid=_rot(arc.mid, ang),
               start_ang=arc.start_ang + ang,
               end_ang=arc.end_ang + ang,
               is_ccw=arc.is_ccw,
               name=arc.name)


def _mirror_arc(arc):
    return Arc(center=(-arc.center[0], arc.center[1]),
               radius=arc.radius,
               start=(-arc.start[0], arc.start[1]),
               end=(-arc.end[0], arc.end[1]),
               mid=(-arc.mid[0], arc.mid[1]),
               start_ang=math.pi - arc.start_ang,
               end_ang=math.pi - arc.end_ang,
               is_ccw=not arc.is_ccw,
               name=arc.name)


def _rotate_line(line, ang):
    return Line(start=_rot(line.start, ang),
                end=_rot(line.end, ang),
                name=line.name)


def _rotate_entity(ent, ang):
    if isinstance(ent, Arc):
        return _rotate_arc(ent, ang)
    elif isinstance(ent, Line):
        return _rotate_line(ent, ang)
    else:
        raise TypeError('Unknown curve type: {0}'.format(type(ent)))


def closed_chain(result):
    """Generate a full closed profile counterclockwise.
    Each tooth pitch joins tangent lines and arcs in this order:
    - For r_tip > 0:
        [right flank, right root arc, left root arc, left flank, left fillet, outside arc, right fillet] (7 segments).
    - For r_tip == 0:
        [right flank, right root arc, left root arc, left flank, outside arc] (5 segments).

    All joins are tangent (G1 continuous), with coincident endpoints and zero gap.
    """
    if not result.ok:
        raise ValueError('Could not solve the groove: {0}'.format(result.message))

    if getattr(result, 'profile_chain', None) is not None:
        return list(result.profile_chain)

    z = int(result.teeth)
    pitch_ang = result.pitch_angle
    Ro = result.outer_radius

    bottom_arc, line_right, line_left, pts = groove_arcs(result)
    arc_bottom_right = pts[13]
    arc_bottom_left = pts[14]
    arc_fillet_r = pts[8]
    arc_fillet_l = pts[9]

    chain = []

    for i in range(z):
        ang_i = i * pitch_ang
        ang_next = ((i + 1) % z) * pitch_ang

        e_lr = _rotate_entity(line_right, ang_i)
        e_abr = _rotate_entity(arc_bottom_right, ang_i)
        e_abl = _rotate_entity(arc_bottom_left, ang_i)
        e_ll = _rotate_entity(line_left, ang_i)

        if arc_fillet_l is not None:
            e_afl = _rotate_entity(arc_fillet_l, ang_i)
            tip_s = e_afl.end
        else:
            e_afl = None
            tip_s = e_ll.end

        if arc_fillet_r is not None:
            e_afr_next = _rotate_entity(arc_fillet_r, ang_next)
            tip_e = e_afr_next.start
        else:
            e_afr_next = None
            e_lr_next = _rotate_entity(line_right, ang_next)
            tip_e = e_lr_next.start

        ang_tip_s = math.atan2(tip_s[1], tip_s[0])
        ang_tip_e = math.atan2(tip_e[1], tip_e[0])
        sw = (ang_tip_e - ang_tip_s) % (2.0 * math.pi)
        mid_ang = ang_tip_s + sw / 2.0
        mid = (Ro * math.cos(mid_ang), Ro * math.sin(mid_ang))
        e_outer = Arc(center=(0.0, 0.0), radius=Ro,
                      start=tip_s, end=tip_e, mid=mid,
                      start_ang=ang_tip_s, end_ang=ang_tip_e, is_ccw=True, name='Tooth Tip Outside Arc')

        tooth_ents = [e_lr, e_abr, e_abl, e_ll]
        if e_afl is not None:
            tooth_ents.append(e_afl)
        tooth_ents.append(e_outer)
        if e_afr_next is not None:
            tooth_ents.append(e_afr_next)

        chain.extend(tooth_ents)

    # Reuse exact endpoint coordinates so consecutive segments have zero gap.
    for k in range(len(chain)):
        next_k = (k + 1) % len(chain)
        chain[next_k].start = chain[k].end

    return chain


def groove_positions(result):
    """Return the individual groove arcs and opening angles.

    Each groove returns ((arcs...), a_right, a_left).
    """
    if not result.ok:
        raise ValueError('Could not solve the groove: {0}'.format(result.message))
    chain = closed_chain(result)
    z = int(result.teeth)
    per_tooth = len(chain) // z
    out = []
    for i in range(z):
        sub = chain[i * per_tooth : (i + 1) * per_tooth]
        outer_arc = [a for a in sub if a.name == 'Tooth Tip Outside Arc'][0]
        a_left = outer_arc.start_ang
        a_right = outer_arc.end_ang
        out.append((tuple(sub), a_right, a_left))
    return out


def tip_arcs(result):
    """Return a sequence of tooth tip outside arcs."""
    if not result.ok:
        raise ValueError('Could not solve the groove: {0}'.format(result.message))
    chain = closed_chain(result)
    return [a for a in chain if isinstance(a, Arc) and a.name == 'Tooth Tip Outside Arc']


def tip_arc_pairs(result):
    """Return (start angle, end angle, sweep) for the CCW tooth tip arc."""
    arcs = tip_arcs(result)
    return [(a.start_ang, a.end_ang, a.sweep) for a in arcs]


def tip_arc_stats(result):
    """Return (minimum tip angle, maximum tip angle, single groove angle) in radians."""
    arcs = tip_arcs(result)
    if not arcs:
        return (0.0, 0.0, 0.0)
    sweeps = [a.sweep for a in arcs]
    pitch_angle = 2.0 * math.pi / result.teeth
    slot_angle = (pitch_angle - sweeps[0]) % (2.0 * math.pi)
    return (min(sweeps), max(sweeps), slot_angle)


def sample_chain(chain, tolerance=0.01):
    pts = []
    for ent in chain:
        if isinstance(ent, Arc):
            n = chord_segments(ent.radius, ent.sweep, tolerance)
            direction = 1.0 if ent.is_ccw else -1.0
            for i in range(n):
                ang = ent.start_ang + direction * ent.sweep * (i / float(n))
                pts.append((ent.center[0] + ent.radius * math.cos(ang),
                            ent.center[1] + ent.radius * math.sin(ang)))
        elif isinstance(ent, Line):
            pts.append(ent.start)
    return pts


def chain_gap_report(arcs):
    """Check closure and return the largest endpoint gap in mm."""
    if not arcs:
        return float('inf')
    worst = 0.0
    for i in range(len(arcs)):
        a = arcs[i]
        b = arcs[(i + 1) % len(arcs)]
        worst = max(worst, _len(_sub(a.end, b.start)))
    return worst


def polygon_area(pts):
    if len(pts) < 3:
        return 0.0
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return s / 2.0


def belt_fit(result, samples=None):
    """Compare nominal groove depth and belt tooth height for reference."""
    spec = get_htd_spec(result.pitch)
    hb_belt = spec['hb']
    r_bt_belt = spec['r_bt']
    r_bf_belt = spec['r_bf']

    tip_gap = result.groove_depth - hb_belt
    bottom_excess = result.bottom_arc.radius - r_bt_belt
    # The legacy root arc center is always (0, Ro-hg+rb). Extra clearance adds to hg and rb,
    # so the input clearance is not a measurement of center displacement.
    nominal_bottom_y = result.outer_radius - spec['hg'] + spec['rb']
    center_shift = _len(_sub(result.bottom_arc.center, (0.0, nominal_bottom_y)))
    flank_radius_excess = (result.flank_arc.radius - r_bf_belt) if result.flank_arc is not None else 0.0

    warnings = []
    if tip_gap < -1e-9:
        warnings.append(('error', 'The belt tooth exceeds the pulley groove depth by {0:.4f} mm.'.format(-tip_gap)))
    if bottom_excess < -1e-9:
        warnings.append(('warn', 'The groove root radius is smaller than the belt tooth tip radius.'))

    return {
        'ok': tip_gap >= -1e-9,
        'tip_gap': tip_gap,
        'clearance': result.clearance,
        'bottom_excess': bottom_excess,
        'center_shift': center_shift,
        'flank_radius_excess': flank_radius_excess,
        'warnings': warnings,
        'full_profile_checked': False,
        'scope': 'nominal_depth_only',
    }


def pitch_diameter(pitch, teeth):
    return pitch * teeth / math.pi


def recommended_bore(result):
    root_d = result.root_diameter
    hi = max(4.0, root_d * 0.40)
    lo = min(6.0, max(3.0, hi * 0.35))
    return (lo, hi)


def chord_segments(radius, sweep, tolerance=0.01):
    if not all(math.isfinite(v) for v in (radius, sweep, tolerance)):
        raise ValueError('Arc sampling parameters must be finite.')
    if tolerance <= 0:
        raise ValueError('Sampling tolerance must be positive.')
    if radius <= 0 or sweep <= 0:
        return 1
    tol = tolerance
    if tol >= radius:
        return 2
    # acos(1-tol/r) can round to zero at large radius and small tolerance.
    # Use the numerically stable sagitta formula without a segment cap that violates the tolerance.
    half = 2.0 * math.asin(math.sqrt(tol / radius / 2.0))
    if half == 0.0:
        raise ValueError('Sampling tolerance is below floating-point resolution.')
    return max(2, int(math.ceil(sweep / (2.0 * half))))


# ---------------------------------------------------------------------------
# Concurrent batch processing
# ---------------------------------------------------------------------------

def solve_groove_batch(params_list, max_workers=None):
    """Solve batches of pulley grooves in parallel to speed up parameter sweeps."""
    workers = max_workers or min(32, (os.cpu_count() or 4) + 4)

    def _worker(item):
        if isinstance(item, dict):
            return solve_groove(**item)
        elif isinstance(item, (tuple, list)):
            return solve_groove(*item)
        else:
            raise TypeError('params_list entries must be dicts, tuples, or lists.')

    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        return list(executor.map(_worker, params_list))
