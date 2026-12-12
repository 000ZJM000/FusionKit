# -*- coding: utf-8 -*-
"""
Offline geometry checks for the nominal HTD pulley model
======================================================

    python tests/test_geometry.py

Coverage:
    1. Reference belt tooth dimensions and size lookup.
    2. Exact groove tangency, root arc sweep, and closed full profiles.
    3. Parallel sweep of nominal sizes and common tooth counts (211 combinations).
    4. Invalid input rejection.
    5. Sensitivity to clearance, flank angle, tip radius, and outside diameter reduction.
    6. Parallel batch solver (solve_groove_batch).
"""

import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, 'lib'))

from tpg import geometry as G          # noqa: E402
from tpg import profiles as P          # noqa: E402

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass

PASS = []
FAIL = []


def check(name, ok, detail=''):
    if ok:
        PASS.append(name)
    else:
        FAIL.append('{0}  {1}'.format(name, detail))


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


# ---------------------------------------------------------------------------
# 1. Belt tooth reference dimensions and analytic results
# ---------------------------------------------------------------------------

def verify_belt_tooth():
    print('\n[1] Belt tooth reference checks')
    print('{0:<6}{1:>10}{2:>10}{3:>10}{4:>10}{5:>12}'.format(
        'Pitch', 'r_bt', 'r_bf', 'hb', 'Half opening', 'Tip low point z'))
    print('-' * 62)
    for pitch in (2.0, 3.0, 5.0, 8.0, 14.0, 20.0):
        b = G.solve_belt_tooth(pitch)
        r_bt, r_bf = b['r_bt'], b['r_bf']
        hb = b['hb']

        print('{0:<6g}{1:>10.4f}{2:>10.4f}{3:>10.4f}{4:>10.4f}{5:>12.4f}'.format(
            pitch, r_bt, r_bf, hb, b['half_width'], b['tip_lowest_z']))

        check('p={0:g} belt tip radius is positive'.format(pitch), r_bt > 0)
        check('p={0:g} belt flank radius is positive'.format(pitch), r_bf > 0)
        check('p={0:g} belt tooth height is positive'.format(pitch), hb > 0)
        check('p={0:g} groove opening half-width is plausible'.format(pitch),
              0.15 * pitch < b['half_width'] < 0.45 * pitch,
              '{0:.4f} ({1:.3f}p)'.format(b['half_width'], b['half_width'] / pitch))


def verify_arc_sweep():
    print('\n[1.5] Arc.sweep across the ±π branch cut')
    arc_ccw = G.Arc(center=(0, 0), radius=10.0, start=(0, 0), end=(0, 0), mid=(0, 0),
                    start_ang=3.0, end_ang=-3.0, is_ccw=True, name='cross_pi_ccw')
    expected_ccw = (-3.0 - 3.0) % (2.0 * math.pi)
    check('CCW sweep crosses the branch cut correctly', abs(arc_ccw.sweep - expected_ccw) < 1e-12,
          'got {0}, expected {1}'.format(arc_ccw.sweep, expected_ccw))
    check('CCW sweep is positive and below 2π', 0 < arc_ccw.sweep < 2.0 * math.pi)

    arc_cw = G.Arc(center=(0, 0), radius=10.0, start=(0, 0), end=(0, 0), mid=(0, 0),
                   start_ang=-3.0, end_ang=3.0, is_ccw=False, name='cross_pi_cw')
    expected_cw = (-3.0 - 3.0) % (2.0 * math.pi)
    check('CW sweep crosses the branch cut correctly', abs(arc_cw.sweep - expected_cw) < 1e-12,
          'got {0}, expected {1}'.format(arc_cw.sweep, expected_cw))
    print('  Arc.sweep branch-cut test passed')


# ---------------------------------------------------------------------------
# 2. Individual groove geometry, reference clearance, and arc sweep
# ---------------------------------------------------------------------------

def verify_case(label, pitch, teeth, clearance=None, **kw):
    res = G.solve_groove(pitch, teeth, clearance=clearance, **kw)
    if not res.ok:
        check(label, False, 'Solve failed: ' + str(res.message))
        return None

    fit = G.belt_fit(res)

    try:
        chain = G.closed_chain(res)
        gap = G.chain_gap_report(chain)
    except ValueError as err:
        check(label + ' | Closed chain can be built', False, str(err))
        return res

    b = res.bottom_arc
    f = res.flank_arc

    has_fillet = (res.r_tip is not None and res.r_tip > 1e-9)
    per_tooth = len(chain) // int(teeth)
    expected_segments = per_tooth * int(teeth)
    tot_b = b.sweep_deg

    print('{0:<16} PCD={1:>9.4f} OD={2:>9.4f} Root={3:>8.4f} Depth={4:>7.4f} '
          'Half opening={5:>7.4f} Tip width={6:>7.4f} Root sweep={7:>6.1f}° Segments={8:>4d}'
          .format(label, res.pitch_diameter, res.outer_diameter,
                  res.groove_lowest, res.groove_depth, res.groove_half_width,
                  res.tip_width, tot_b, len(chain)))

    check(label + ' | Full profile closes (gap < 1e-12)', gap < 1e-12, 'gap={0:.3e}'.format(gap))
    check(label + ' | Segment count = {0}×teeth'.format(per_tooth),
          len(chain) == expected_segments,
          '{0} vs {1}'.format(len(chain), expected_segments))
    check(label + ' | Nominal fit check passes', fit['ok'], str(fit['warnings']))
    check(label + ' | Reference tip clearance is nonnegative', fit['tip_gap'] >= -1e-9,
          'tip={0:.5f}'.format(fit['tip_gap']))
    check(label + ' | Root radius is at least the belt tip radius', fit['bottom_excess'] >= -1e-9,
          'excess={0:.5f}'.format(fit['bottom_excess']))
    check(label + ' | Outside diameter is smaller than pitch diameter',
          res.outer_radius < res.pitch_radius,
          'Rout={0:.4f} Rp={1:.4f}'.format(res.outer_radius, res.pitch_radius))
    check(label + ' | Groove root is inside the outside circle',
          res.groove_lowest < res.outer_radius,
          '{0:.4f} < {1:.4f}'.format(res.groove_lowest, res.outer_radius))
    check(label + ' | Tooth tip width is positive', res.tip_width > 0,
          '{0:.4f}'.format(res.tip_width))

    # A normal HTD root arc sweeps 100°–200°. Reject distorted long arcs such as 318°.
    check(label + ' | Root sweep lies between 100° and 200°', 100.0 <= tot_b <= 200.0,
          'got {0:.2f}° (unexpected long arc)'.format(tot_b))

    # The left and right root arcs meet at the lowest point.
    abr = getattr(res, 'bottom_arc_right', None)
    abl = getattr(res, 'bottom_arc_left', None)
    check(label + ' | Left and right root arcs exist', abr is not None and abl is not None)
    if abr is not None and abl is not None:
        check(label + ' | Root arcs meet at the groove center', _dist(abr.end, abl.start) < 1e-12)
        check(label + ' | Both arc radii equal the groove root radius',
              abs(abr.radius - res.r_bt) < 1e-9 and abs(abl.radius - res.r_bt) < 1e-9)
        check(label + ' | Root arc centers coincide', _dist(abr.center, abl.center) < 1e-12)

    # Check tangency of the root arc and straight flanks.
    lr = getattr(res, 'line_right', None)
    if lr is not None:
        check(label + ' | Root and flank share their tangent point',
              _dist(b.start, res.contact_right) < 1e-9 and
              _dist(lr.end, res.contact_right) < 1e-9)
        nb = (res.contact_right[0] - b.center[0], res.contact_right[1] - b.center[1])
        vl = (lr.end[0] - lr.start[0], lr.end[1] - lr.start[1])
        dot_nl = abs(nb[0] * vl[0] + nb[1] * vl[1]) / (G._len(nb) * G._len(vl))
        check(label + ' | Root arc is tangent to the straight flank', dot_nl < 1e-9, 'dot={0:.3e}'.format(dot_nl))

    check(label + ' | Groove opening is on the outside circle',
          abs(_dist(res.exit_right, (0.0, 0.0)) - res.outer_radius) < 1e-9,
          '{0:.3e}'.format(abs(_dist(res.exit_right, (0, 0)) - res.outer_radius)))

    # Check tooth tip fillet geometry and tangency.
    if has_fillet:
        check(label + ' | Tooth tip fillet radius is positive', res.r_tip > 0)
        check(label + ' | Fillet arc exists', res.tip_fillet_arc_right is not None)
        check(label + ' | Outside tangent point lies on the pulley outside circle',
          abs(G._len(res.tip_out_right) - res.outer_radius) < 1e-9)
        check(label + ' | Outside tangent point lies on the fillet circle',
          abs(_dist(res.tip_out_right, res.tip_fillet_center_right) - res.r_tip) < 1e-9)
        check(label + ' | Flank tangent point lies on the flank line',
          _dist(res.tip_flank_right, lr.start) < 1e-9 if lr is not None else True)
        check(label + ' | Flank tangent point lies on the fillet circle',
          abs(_dist(res.tip_flank_right, res.tip_fillet_center_right) - res.r_tip) < 1e-9)

        # Check collinear normals at the tangent point.
        no = res.tip_out_right
        nto = (res.tip_out_right[0] - res.tip_fillet_center_right[0],
               res.tip_out_right[1] - res.tip_fillet_center_right[1])
        cross_out = abs(no[0] * nto[1] - no[1] * nto[0]) / (G._len(no) * G._len(nto))
        check(label + ' | The fillet and outside circle have collinear normals', cross_out < 1e-12, 'sin={0:.3e}'.format(cross_out))

    # Check nominal reference dimensions (JB/T 7512.2 and ISO 13050).
    if res.clearance == 0.0 and getattr(res, 'r_bt_ratio', None) is None:
        sp = G.get_htd_spec(res.pitch)
        check(label + ' | Root radius matches the reference R={0:.2f} mm'.format(sp['rb']),
              abs(b.radius - sp['rb']) < 1e-4,
              'got {0:.4f}, expected {1:.4f}'.format(b.radius, sp['rb']))
        check(label + ' | Pitch line offset matches the reference u={0:.4f} mm'.format(sp['u']),
              abs((res.pitch_radius - res.outer_radius) - sp['u']) < 1e-4,
              'got {0:.4f}, expected {1:.4f}'.format(res.pitch_radius - res.outer_radius, sp['u']))
        if lr is not None:
            mouth_w = math.hypot(lr.start[0] - res.line_left.end[0], lr.start[1] - res.line_left.end[1])
            check(label + ' | The tangent flank segment exists and has positive length', G._len(G._sub(lr.start, lr.end)) > 0)
            check(label + ' | Theoretical groove width is positive', getattr(res, 'theoretical_slot_width', 0) > 0)

    sweeps = [p[2] for p in G.tip_arc_pairs(res)]
    check(label + ' | Tooth tip arc width is positive', all(s > 0 for s in sweeps),
          'min={0:.6f}'.format(min(sweeps) if sweeps else -1))

    poly = G.sample_chain(chain, tolerance=0.005)
    check(label + ' | Signed area is positive (CCW)', G.polygon_area(poly) > 0,
          '{0:.4f}'.format(G.polygon_area(poly)))

    return res


# ---------------------------------------------------------------------------
# 2.5 Check parallel batch solving
# ---------------------------------------------------------------------------

def verify_batch_solve():
    print('\n[2.5] Parallel solve_groove_batch test')
    params_list = [
        {'pitch': 2.0, 'teeth': 16},
        {'pitch': 3.0, 'teeth': 24},
        {'pitch': 5.0, 'teeth': 20, 'clearance': 0.1},
        {'pitch': 8.0, 'teeth': 30},
        {'pitch': 14.0, 'teeth': 40},
        {'pitch': 20.0, 'teeth': 30},
    ]
    serial_results = [G.solve_groove(**p) for p in params_list]
    parallel_results = G.solve_groove_batch(params_list, max_workers=4)

    check('Batch result count matches', len(serial_results) == len(parallel_results))
    for i, (s, p) in enumerate(zip(serial_results, parallel_results)):
        check('Batch [{0}] success status matches'.format(i), s.ok == p.ok and s.ok is True)
        check('Batch [{0}] pitch diameter matches'.format(i), abs(s.pitch_diameter - p.pitch_diameter) < 1e-12)
        check('Batch [{0}] groove depth matches'.format(i), abs(s.groove_depth - p.groove_depth) < 1e-12)
        check('Batch [{0}] tip width matches'.format(i), abs(s.tip_width - p.tip_width) < 1e-12)
    print('  Parallel batch test passed ({0} tasks)'.format(len(params_list)))


# ---------------------------------------------------------------------------
# 3. Parallel sweep across all sizes
# ---------------------------------------------------------------------------

def scan_models():
    print('\n[3] Parallel sweep of all sizes and common tooth counts')
    total = 0
    bad = 0
    tasks = []
    for mid in P.model_ids('HTD'):
        m = P.model('HTD', mid)
        pitch = m['pitch_mm']
        for z in m['z_typical']:
            tasks.append((mid, pitch, z))

    batch_params = [{'pitch': pitch, 'teeth': z} for mid, pitch, z in tasks]
    batch_results = G.solve_groove_batch(batch_params)

    shown_per_model = {}
    for (mid, pitch, z), res in zip(tasks, batch_results):
        total += 1
        if not res.ok:
            bad += 1
            print('  !! {0} z={1} failed: {2}'.format(mid, z, res.message))
            continue
        try:
            chain = G.closed_chain(res)
            gap = G.chain_gap_report(chain)
        except ValueError as err:
            bad += 1
            print('  !! {0} z={1} closure failed: {2}'.format(mid, z, err))
            continue
        if gap > 1e-12:
            bad += 1
            print('  !! {0} z={1} closure gap {2:.3e}'.format(mid, z, gap))
            continue
        per_tooth = len(chain) // z
        expected_n = per_tooth * z
        if len(chain) != expected_n:
            bad += 1
            print('  !! {0} z={1} wrong segment count: {2} != {3}'.format(mid, z, len(chain), expected_n))
            continue
        fit = G.belt_fit(res)
        if not fit['ok']:
            bad += 1
            print('  !! {0} z={1} nominal fit check failed: {2}'.format(mid, z, fit['warnings']))
            continue
        if res.tip_width <= 0:
            bad += 1
            print('  !! {0} z={1} nonpositive tooth tip width'.format(mid, z))
            continue
        # Check root arc sweep.
        tot_b = res.bottom_arc.sweep_deg
        if not (100.0 <= tot_b <= 200.0):
            bad += 1
            print('  !! {0} z={1} unexpected root arc sweep: {2:.2f}°'.format(
                mid, z, tot_b))
            continue

        shown = shown_per_model.get(mid, 0)
        if shown < 2:
            print('{0:<6}{1:>6}  PCD={2:>9.4f} OD={3:>9.4f} Depth={4:>7.4f} '
                  'Tip width={5:>7.4f} Root sweep={6:>6.1f}° Tip clearance={7:>8.5f}'.format(
                      mid, z, res.pitch_diameter, res.outer_diameter,
                      res.groove_depth, res.tip_width, tot_b, fit['tip_gap']))
            shown_per_model[mid] = shown + 1

    check('All size checks passed', bad == 0, '{0}/{1} failed'.format(bad, total))
    print('Checked {0} combinations in parallel, with {1} failures'.format(total, bad))


# ---------------------------------------------------------------------------
# 4. Invalid inputs
# ---------------------------------------------------------------------------

def scan_invalid():
    print('\n[4] Invalid inputs')
    cases = [
        ('Zero pitch', dict(pitch=0, teeth=20)),
        ('Negative pitch', dict(pitch=-5, teeth=20)),
        ('Two teeth', dict(pitch=5, teeth=2)),
        ('Fractional tooth count', dict(pitch=5, teeth=20.5)),
        ('Negative clearance', dict(pitch=5, teeth=20, clearance=-1)),
        ('Negative outside diameter reduction', dict(pitch=5, teeth=20, od_drop=-1.0)),
        ('Excessive tooth tip radius', dict(pitch=5, teeth=20, r_bt_ratio=6.0)),
        ('Three teeth', dict(pitch=5, teeth=3)),
        ('Negative tip fillet', dict(pitch=5, teeth=20, r_tip=-0.5)),
        ('Tip fillet >= rf', dict(pitch=5, teeth=20, r_tip=1.5)),
        ('Oversized tip fillet', dict(pitch=5, teeth=20, r_tip=5.0)),
    ]
    for name, kw in cases:
        res = G.solve_groove(**kw)
        check('Invalid input rejected: ' + name, not res.ok, 'Unexpected ok=True')


# ---------------------------------------------------------------------------
# 5. Parameter sensitivity
# ---------------------------------------------------------------------------

def scan_sensitivity():
    print('\n[5] Parameter sensitivity (5M / 20 teeth)')

    print('\n-- Extra clearance --')
    print('{0:>10}{1:>11}{2:>11}{3:>11}{4:>10}'.format(
        'Clearance mm', 'Outside D', 'Depth', 'Tip width', 'Tip clearance'))
    print('-' * 55)
    for c in (0.0, 0.05, 0.1, 0.2, 0.3):
        res = G.solve_groove(5.0, 20, clearance=c)
        if c == 0.3:
            check('Clearance of 0.3 must not solve by shrinking the fillet', not res.ok, res.message)
            continue
        if not res.ok:
            check('Clearance {0} can be solved'.format(c), False, res.message)
            continue
        fit = G.belt_fit(res)
        print('{0:>10.3f}{1:>11.4f}{2:>11.4f}{3:>11.4f}{4:>10.5f}'
              .format(c, res.outer_diameter, res.groove_depth, res.tip_width, fit['tip_gap']))
        check('Clearance {0} can be solved'.format(c), True)
        check('Clearance {0} gives normal arcs'.format(c), res.bottom_arc is not None)
        tot_b = res.bottom_arc.sweep_deg
        check('Clearance {0} gives an undistorted root arc'.format(c), 100.0 <= tot_b <= 200.0)

    print('\n-- Flank angle --')
    print('{0:>10}{1:>11}{2:>11}{3:>11}{4:>11}'.format(
        'Flank angle °', 'r_bf', 'Depth', 'Tip width', 'Root sweep °'))
    print('-' * 58)
    for th in (10.0, 16.0, 20.0, 26.0, 32.0, 40.0):
        res = G.solve_groove(5.0, 20, flank_angle_deg=th)
        if not res.ok:
            print('{0:>10.1f}  failed: {1}'.format(th, res.message))
            continue
        tot_b = res.bottom_arc.sweep_deg
        print('{0:>10.1f}{1:>11.4f}{2:>11.4f}{3:>11.4f}{4:>11.1f}'.format(
            th, res.r_bf, res.groove_depth, res.tip_width, tot_b))

    print('\n-- Outside diameter reduction ratio --')
    print('{0:>12}{1:>12}{2:>12}{3:>12}'.format(
        'od_drop/p', 'Outside D', 'Depth', 'Tip width'))
    print('-' * 50)
    for k in (0.0, 0.15, 0.2286, 0.35, 0.45):
        res = G.solve_groove(5.0, 20, od_drop=k * 5.0)
        if not res.ok:
            print('{0:>12.3f}  failed: {1}'.format(k, res.message))
            continue
        print('{0:>12.3f}{1:>12.4f}{2:>12.4f}{3:>12.4f}'.format(
            k, res.outer_diameter, res.groove_depth, res.tip_width))

    print('\n-- Tooth tip fillet radius rt --')
    print('{0:>10}{1:>11}{2:>11}{3:>11}{4:>11}'.format(
        'rt(mm)', 'Outside D', 'Depth', 'Tip width', 'Segments'))
    print('-' * 58)
    for rt_val in (0.0, 0.10, 0.25, 0.40):
        res = G.solve_groove(5.0, 20, r_tip=rt_val)
        if not res.ok:
            print('{0:>10.2f}  failed: {1}'.format(rt_val, res.message))
            continue
        ch = G.closed_chain(res)
        gap = G.chain_gap_report(ch)
        print('{0:>10.2f}{1:>11.4f}{2:>11.4f}{3:>11.4f}{4:>11d}'.format(
            rt_val, res.outer_diameter, res.groove_depth, res.tip_width, len(ch)))
        check('rt={0:.2f} can be solved'.format(rt_val), res.ok)
        check('rt={0:.2f} closes (gap < 1e-12)'.format(rt_val), gap < 1e-12)
        expected_n = (7 if rt_val > 0.0 else 5) * 20
        check('rt={0:.2f} segment count is correct'.format(rt_val), len(ch) == expected_n)


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    print('=' * 78)
    print('Timing Pulley Generator — Offline nominal HTD geometry checks')
    print('=' * 78)

    verify_belt_tooth()
    verify_arc_sweep()

    print('\n[2] Groove geometry, nominal fit, and closure')
    verify_case('5M-20T', 5.0, 20)
    verify_case('5M-20T c=0.1', 5.0, 20, clearance=0.1)
    verify_case('5M-20T c=0.2', 5.0, 20, clearance=0.2)
    verify_case('5M-20T r_tip=0', 5.0, 20, r_tip=0)
    verify_case('5M-20T r_tip=0.35', 5.0, 20, r_tip=0.35)
    verify_case('5M-10T', 5.0, 10)
    verify_case('5M-216T', 5.0, 216)
    verify_case('2M-14T', 2.0, 14)
    verify_case('2M-20T', 2.0, 20)
    verify_case('3M-30T', 3.0, 30)
    verify_case('8M-30T', 8.0, 30)
    verify_case('14M-40T', 14.0, 40)
    verify_case('20M-30T', 20.0, 30)

    verify_batch_solve()
    scan_models()
    scan_invalid()
    scan_sensitivity()

    print('\n' + '=' * 78)
    print('{0} passed, {1} failed'.format(len(PASS), len(FAIL)))
    if FAIL:
        print('\nFailures:')
        for f in FAIL[:40]:
            print('  x ' + f)
        return 1
    print('All checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
