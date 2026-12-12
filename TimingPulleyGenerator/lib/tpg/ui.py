# -*- coding: utf-8 -*-
"""
Command dialog and parameter inputs
======================

The controls are organized by tab:

    Basic Parameters   Profile family, size, tooth count, and custom pitch
    Groove Geometry    Fillet radius, flank angle, clearance, outside diameter reduction, and groove depth
    Bore and Keyway    Bore diameter, keyway, and set screw holes
    Output Options     Sketch name, replacement, construction curves, text, and polyline fallback
    Results and Preview   Live calculation summary

Calculate derived values live and let the user override reference dimensions.
"""

import math
import os
import csv

import adsk.core
import adsk.fusion

from . import geometry as G
from . import profiles as P
from . import gt as GT

# Input IDs
ID_PROFILE = 'profile_family'
ID_MODEL = 'profile_model'
ID_TEETH = 'teeth'
ID_TEETH_LIST = 'teeth_list'
ID_PITCH = 'pitch'
ID_PITCH_AUTO = 'pitch_auto'
ID_TARGET_PLANE = 'target_plane'
ID_CENTER_POINT = 'center_point'
ID_RBT = 'r_bt_ratio'
ID_THETA = 'theta_deg'
ID_CLEAR = 'clearance'
ID_ODDROP = 'od_drop'
ID_DEPTH = 'depth_ratio'
ID_TIP_FILLET = 'tip_fillet'
ID_GT_SAMPLING = 'gt_sampling_mode'
ID_GT_SAMPLES = 'gt_samples_per_tooth'
ID_GT_TOLERANCE = 'gt_tolerance'
ID_GT_HINT = 'gt_sampling_hint'
ID_COMPACT_GT = 'compact_gt'
ID_SKETCH_NAME = 'sketch_name'
ID_REPLACE = 'replace'
ID_PITCH_CIRCLE = 'draw_pitch_circle'
ID_ROOT_CIRCLE = 'draw_root_circle'
ID_OUTER_CIRCLE = 'draw_outer_circle'
ID_MOUTH_LINE = 'draw_mouth_line'
ID_CENTER_LINE = 'draw_center_line'
ID_LABELS = 'draw_labels'
ID_FALLBACK = 'sampled_fallback'
ID_SUMMARY = 'summary'
ID_WARN = 'warn'
ID_STATS = 'stats'

_sep_i = [0]


def _sid(tag):
    _sep_i[0] += 1
    return '{0}_{1}'.format(tag, _sep_i[0])


def _set_value_input(inp, expr_str, float_val=None):
    """Set a Fusion ValueCommandInput safely.
    In Fusion the value property is read-only. Set expression instead.
    Also support direct assignment to value in the test stub.
    """
    if inp is None:
        return
    try:
        inp.expression = str(expr_str)
    except Exception:
        pass
    if float_val is not None:
        try:
            inp.value = float_val
        except Exception:
            pass


class Dialog(object):
    """Command dialog state and controls."""

    def __init__(self, design):
        self.design = design
        self.inputs = None
        self.el = {}              # id -> CommandInput
        self.is_dark = True
        self._suppress = False    # Suppress recursive inputChanged events.
        self.units = 'mm'
        self.last_result = None
        self.last_error = ''

    # ------------------------------------------------------------------
    # Build the dialog
    # ------------------------------------------------------------------

    def create(self, inputs):
        self.inputs = inputs
        self._detect_theme()
        self._suppress = True
        try:
            self._build(inputs)
        finally:
            self._suppress = False
        self.update(read_only=False)

    def _detect_theme(self):
        try:
            th = adsk.core.Application.get().preferences.generalPreferences \
                .activeUserInterfaceTheme
            self.is_dark = (th == adsk.core.UserInterfaceThemes
                            .DarkBlueUserInterfaceTheme)
        except Exception:
            self.is_dark = True

    # -- Tabs ------------------------------------------------------------

    def _build(self, inputs):
        tab1 = inputs.addTabCommandInput(_sid('tab'), 'Basic Parameters')
        t1 = tab1.children
        self._build_basic(t1)

        tab2 = inputs.addTabCommandInput(_sid('tab'), 'Groove Geometry')
        self._build_groove(tab2.children)

        tab3 = inputs.addTabCommandInput(_sid('tab'), 'Output Options')
        self._build_output(tab3.children)

        tab4 = inputs.addTabCommandInput(_sid('tab'), 'Results and Preview')
        self._build_result(tab4.children)

    # -- Basic Parameters -----------------------------------------------

    def _build_basic(self, inp):
        # Two-level family and size selectors.
        def _add_filter_safe(sel_input, filter_name):
            try:
                sel_input.addSelectionFilter(filter_name)
            except Exception:
                pass

        sel_plane = inp.addSelectionInput(
            ID_TARGET_PLANE, 'Placement Plane', 'Select a face or construction plane, or use the active sketch or XY plane by default.')
        for f in ['PlanarFaces', 'ConstructionPlanes', 'Profiles', 'Sketches']:
            _add_filter_safe(sel_plane, f)
        sel_plane.setSelectionLimits(0, 1)
        self.el[ID_TARGET_PLANE] = sel_plane

        sel_center = inp.addSelectionInput(
            ID_CENTER_POINT, 'Center Point', 'Select a sketch point, vertex, arc, or circular edge. Defaults to the origin.')
        for f in ['SketchPoints', 'Vertices', 'ConstructionPoints',
                  'CircularEdges', 'SketchCurves']:
            _add_filter_safe(sel_center, f)
        sel_center.setSelectionLimits(0, 1)
        self.el[ID_CENTER_POINT] = sel_center

        inp.addSeparatorCommandInput(_sid('sep'))

        fams = P.family_ids()
        dd = inp.addDropDownCommandInput(ID_PROFILE, 'Profile Family',
                                         adsk.core.DropDownStyles.TextListDropDownStyle)
        for i, fid in enumerate(fams):
            f = P.family(fid)
            label = f['name'] if f['implemented'] else '{0} (Unavailable)'.format(f['name'])
            dd.listItems.add(label, i == 0)
        self.el[ID_PROFILE] = dd
        self._families = fams

        dd2 = inp.addDropDownCommandInput(ID_MODEL, 'Size',
                                          adsk.core.DropDownStyles.TextListDropDownStyle)
        self._fill_models(dd2, fams[0])
        self.el[ID_MODEL] = dd2

        self.el[ID_PITCH_AUTO] = inp.addBoolValueInput(
            ID_PITCH_AUTO, 'Automatic Pitch (by Size)', True, '', True)
        self.el[ID_PITCH] = inp.addValueInput(
            ID_PITCH, 'Pitch p', 'mm',
            adsk.core.ValueInput.createByString('5.0 mm'))
        self.el[ID_PITCH].isEnabled = False

        self.el[ID_TEETH] = inp.addIntegerSpinnerCommandInput(
            ID_TEETH, 'Teeth z', 6, 400, 1, 20)

        inp.addTextBoxCommandInput(
            _sid('hint'), '',
            'Enter a whole tooth count. Turn off Automatic Pitch to enter a custom pitch.',
            2, True)

    def _fill_models(self, dd, fid):
        dd.listItems.clear()
        ids = P.model_ids(fid)
        f = P.family(fid)
        if not ids:
            # List the declared sizes for unsupported families without enabling selection.
            dd.listItems.add('(A geometry solver is unavailable for this family.)', True)
            dd.isEnabled = False
            return
        dd.isEnabled = True
        for i, mid in enumerate(ids):
            dd.listItems.add(mid, i == 0)

    # -- Groove Geometry ------------------------------------------------

    def _build_groove(self, inp):
        sampling = inp.addDropDownCommandInput(
            ID_GT_SAMPLING, 'GT Sampling Mode', adsk.core.DropDownStyles.TextListDropDownStyle)
        sampling.listItems.add('Automatic by Error Limit', True)
        sampling.listItems.add('Fixed Points per Tooth', False)
        self.el[ID_GT_SAMPLING] = sampling
        self.el[ID_GT_SAMPLES] = inp.addIntegerSpinnerCommandInput(
            ID_GT_SAMPLES, 'Points per Tooth', 9, 513, 2, 33)
        self.el[ID_GT_TOLERANCE] = inp.addValueInput(
            ID_GT_TOLERANCE, 'GT Curve Error Limit', 'mm',
            adsk.core.ValueInput.createByString('0.001 mm'))
        self.el[ID_GT_HINT] = inp.addTextBoxCommandInput(
            ID_GT_HINT, '', 'Use an odd count including both endpoints and the groove floor. In smooth curve mode, sample points '
            'guide the fit. More points give a finer approximation of the theoretical profile.', 2, True)
        inp.addTextBoxCommandInput(
            _sid('hint'), 'Groove Geometry',
            'Overriding HTD dimensions creates a custom profile. '
            'The nominal dimensions are provided as a reference for the model.', 3, True)

        mid = self.current_model()
        p = P.pitch_mm(mid) if mid else 3.0
        spec = G.get_htd_spec(p)

        self.el[ID_RBT] = inp.addValueInput(
            ID_RBT, 'Groove Root Radius Ratio r_b/p', '',
            adsk.core.ValueInput.createByReal(spec['rb'] / p))
        inp.addTextBoxCommandInput(
            _sid('h'), '', 'Use the dimensions for each standard pitch. Custom pitch scales the 5M reference dimensions.', 2, True)

        self.el[ID_THETA] = inp.addValueInput(
            ID_THETA, 'Groove Profile Angle 2β (Reference)', 'deg',
            adsk.core.ValueInput.createByString('{0:g} deg'.format(spec.get('beta', 7.0) * 2.0)))
        inp.addTextBoxCommandInput(
            _sid('h'), '', 'The default solves for groove width. A manual angle is used as entered and rejected if it has no solution.', 2, True)

        self.el[ID_CLEAR] = inp.addValueInput(
            ID_CLEAR, 'Per-Side Clearance Ratio c/p', '',
            adsk.core.ValueInput.createByReal(G.HTD['clearance']))
        inp.addTextBoxCommandInput(
            _sid('h'), '',
            'Defaults to 0.00. Adjust the extra clearance per side for machining or fit.', 1, True)

        self.el[ID_ODDROP] = inp.addValueInput(
            ID_ODDROP, 'Outside Diameter Reduction Ratio 2δ/p', '',
            adsk.core.ValueInput.createByReal(spec['u'] * 2.0 / p))
        inp.addTextBoxCommandInput(
            _sid('h'), '',
            'Outside diameter = pitch diameter − 2δ. Standard 2δ values: 2M 0.508, 3M 0.762 (often 0.760), 5M 1.144, 8M 1.372 mm.', 2, True)

        self.el[ID_DEPTH] = inp.addValueInput(
            ID_DEPTH, 'Groove Depth Ratio h/p', '',
            adsk.core.ValueInput.createByReal(0.0))
        inp.addTextBoxCommandInput(
            _sid('h'), '',
            'Set to 0 to use the reference groove depth.', 1, True)

        self.el[ID_TIP_FILLET] = inp.addValueInput(
            ID_TIP_FILLET, 'Tooth Tip Fillet Radius r_t', 'mm',
            adsk.core.ValueInput.createByString('{0:.2f} mm'.format(spec.get('rt', 0.10 * p))))
        inp.addTextBoxCommandInput(
            _sid('h'), '',
            'Defaults to the reference dimension. The solver preserves the requested radius if the geometry is infeasible.', 2, True)

    # -- Output Options -------------------------------------------------

    def _build_output(self, inp):
        self.el[ID_SKETCH_NAME] = inp.addStringValueInput(
            ID_SKETCH_NAME, 'Sketch Name', 'Timing Pulley')
        self.el[ID_REPLACE] = inp.addBoolValueInput(
            ID_REPLACE, 'Replace Sketch of the Same Name', True, '', False)

        inp.addSeparatorCommandInput(_sid('sep'))
        self.el[ID_PITCH_CIRCLE] = inp.addBoolValueInput(
            ID_PITCH_CIRCLE, 'Add Pitch Circle (Construction)', True, '', True)
        self.el[ID_ROOT_CIRCLE] = inp.addBoolValueInput(
            ID_ROOT_CIRCLE, 'Add Root Circle (Construction)', True, '', True)
        self.el[ID_OUTER_CIRCLE] = inp.addBoolValueInput(
            ID_OUTER_CIRCLE, 'Add Outside Circle (Construction)', True, '', False)
        self.el[ID_MOUTH_LINE] = inp.addBoolValueInput(
            ID_MOUTH_LINE, 'Add Nominal Groove Width Line (Construction)', True, '', True)
        self.el[ID_CENTER_LINE] = inp.addBoolValueInput(
            ID_CENTER_LINE, 'Add Groove Centerlines (Construction)', True, '', True)
        self.el[ID_LABELS] = inp.addBoolValueInput(
            ID_LABELS, 'Add Dimension Text', True, '', False)

        inp.addSeparatorCommandInput(_sid('sep'))
        self.el[ID_FALLBACK] = inp.addBoolValueInput(
            ID_FALLBACK, 'Fall Back to Polylines if Exact Arcs Fail', True, '', True)
        self.el[ID_COMPACT_GT] = inp.addBoolValueInput(
            ID_COMPACT_GT, 'Smooth GT Curves (Recommended)', True, '', True)
        inp.addTextBoxCommandInput(
            _sid('h'), '', 'Fit splines to the conjugate profile to avoid faceted extrusions from sample points. '
            'Turn off for polylines. If spline creation fails while enabled, generation stops.', 3, True)

    # -- Results and Preview --------------------------------------------

    def _build_result(self, inp):
        inp.addTextBoxCommandInput(
            _sid('h'), 'Calculation Results',
            'The geometry solver updates these values as inputs change.', 2, True)

        self.el[ID_SUMMARY] = inp.addTextBoxCommandInput(
            ID_SUMMARY, '', '', 8, True)
        self.el[ID_SUMMARY].isFullWidth = True
        self.el[ID_STATS] = inp.addTextBoxCommandInput(
            ID_STATS, '', '', 3, True)
        self.el[ID_STATS].isFullWidth = True
        self.el[ID_WARN] = inp.addTextBoxCommandInput(
            ID_WARN, '', '', 3, True)
        self.el[ID_WARN].isFullWidth = True

        # This dialog has no image preview.
        # Earlier versions used ImageCommandInput, which failed on some Fusion versions
        # with "invalid argument imageFile" and prevented the dialog from opening.
        # Display the results as numeric text.
        inp.addSeparatorCommandInput(_sid('sep'))
        inp.addTextBoxCommandInput(
            _sid('h'), '',
            'After generating, find the sketch in the Browser. Use the displayed values to check dimensions.', 1, True)

    # ------------------------------------------------------------------
    # Read parameters
    # ------------------------------------------------------------------

    def current_family(self):
        """Return the selected profile family ID.

        Read isSelected from listItems. selectedItem.index
        varies across Fusion versions.
        """
        dd = self.el[ID_PROFILE]
        items = dd.listItems
        for i in range(items.count):
            it = items.item(i)
            if it.isSelected and i < len(self._families):
                return self._families[i]
        return self._families[0]

    def current_model(self):
        fid = self.current_family()
        ids = P.model_ids(fid)
        if not ids:
            return None
        dd = self.el[ID_MODEL]
        items = dd.listItems
        for i in range(items.count):
            it = items.item(i)
            if it.isSelected and it.name in ids:
                return it.name
        return ids[0]

    def read(self):
        """Read all inputs and return a parameter dictionary."""
        fid = self.current_family()
        mid = self.current_model()
        pitch_mm = None
        if mid:
            pitch_mm = P.pitch_mm(mid)

        pitch_auto = self.el[ID_PITCH_AUTO].value
        if not pitch_auto:
            pitch_mm = self.el[ID_PITCH].value * 10.0      # cm -> mm

        # Fusion stores angular values in radians regardless of the displayed unit.
        raw_theta = self.el[ID_THETA].value
        if isinstance(raw_theta, str):
            s = raw_theta.lower().replace('deg', '').replace('度', '').strip()
            theta_deg = float(s)
        else:
            theta_deg = math.degrees(float(raw_theta))

        # Read the selected placement plane and center point entities.
        def _get_selection_entity(inp):
            if inp is not None and getattr(inp, 'selectionCount', 0) > 0:
                try:
                    return inp.selection(0).entity
                except Exception:
                    return None
            return None

        target_plane = _get_selection_entity(self.el.get(ID_TARGET_PLANE))
        center_point = _get_selection_entity(self.el.get(ID_CENTER_POINT))

        tip_fillet_val = self.el[ID_TIP_FILLET].value
        if isinstance(tip_fillet_val, (int, float)):
            tip_fillet_mm = float(tip_fillet_val) * 10.0   # cm -> mm
        else:
            tip_fillet_mm = 0.25

        return {
            'family': fid,
            'model': mid,
            'pitch': pitch_mm,
            'teeth': int(self.el[ID_TEETH].value),
            'target_plane': target_plane,
            'center_point': center_point,
            'r_bt_ratio': self.el[ID_RBT].value,
            'theta_deg': theta_deg,
            'clearance_ratio': self.el[ID_CLEAR].value,
            'od_drop_ratio': self.el[ID_ODDROP].value,
            'depth_ratio': self.el[ID_DEPTH].value,
            'tip_fillet': tip_fillet_mm,
            'sketch_name': self.el[ID_SKETCH_NAME].value,
            'replace': self.el[ID_REPLACE].value,
            'draw_pitch_circle': self.el[ID_PITCH_CIRCLE].value,
            'draw_root_circle': self.el[ID_ROOT_CIRCLE].value,
            'draw_outer_circle': self.el[ID_OUTER_CIRCLE].value,
            'draw_mouth_line': self.el[ID_MOUTH_LINE].value if ID_MOUTH_LINE in self.el else False,
            'draw_center_line': self.el[ID_CENTER_LINE].value if ID_CENTER_LINE in self.el else False,
            'labels': self.el[ID_LABELS].value,
            'sampled_fallback': self.el[ID_FALLBACK].value,
            'gt_sampling_mode': ('point_count' if
                                self.el[ID_GT_SAMPLING].listItems.item(1).isSelected
                                else 'tolerance'),
            'gt_samples_per_tooth': int(self.el[ID_GT_SAMPLES].value),
            'gt_tolerance': self.el[ID_GT_TOLERANCE].value * 10.0,
            'compact_gt': self.el[ID_COMPACT_GT].value,
        }

    # ------------------------------------------------------------------
    # Solve geometry
    # ------------------------------------------------------------------

    def solve(self, p=None):
        """Solve for the current parameters and return (result, error)."""
        if p is None:
            p = self.read()
        pitch = p['pitch']
        if not pitch or pitch <= 0:
            return None, 'Pitch must be greater than zero.'
        fid = p['family']
        if not P.is_implemented(fid):
            return None, ('No geometry solver is available for the {0} profile family.\n'
                          'Supported profiles include HTD nominal dimensions and small-pitch theoretical GT grooves.'
                          .format((P.family(fid) or {}).get('name', fid)))
        if fid == 'GT':
            if pitch != P.pitch_mm(p['model']):
                return None, 'The GT solver requires the manufacturer pitch for the selected size.'
            fixed_count = p.get('gt_sampling_mode') == 'point_count'
            key = (p['model'], p['teeth'],
                   0.001 if fixed_count else p.get('gt_tolerance', 0.001),
                   p.get('gt_samples_per_tooth', 33) if fixed_count else None)
            if key != getattr(self, '_gt_cache_key', None):
                res = GT.solve_groove(*key)
                self._gt_cache_key, self._gt_cache_result = key, res
            res = self._gt_cache_result
            if not res.ok:
                return None, res.message
            if p.get('compact_gt', True):
                try:
                    GT.prepare_smooth_profile(res)
                except (ValueError, ArithmeticError) as error:
                    return None, 'Could not calculate smooth curves: {0}'.format(error)
            res.target_plane, res.center_point = p.get('target_plane'), p.get('center_point')
            return res, ''
        try:
            spec = G.get_htd_spec(pitch)
            r_bt_ratio = p['r_bt_ratio']
            od_drop_val = p['od_drop_ratio'] * pitch
            flank_angle_deg = p['theta_deg']
            # Use the absolute reference dimensions while the parameters match their defaults.
            std_rbt = spec['rb'] / pitch
            std_oddrop = spec['u'] * 2.0
            std_theta = spec.get('beta', 7.0) * 2.0
            if abs(r_bt_ratio - std_rbt) < 1e-10:
                r_bt_ratio = None
            if abs(od_drop_val - std_oddrop) < 1e-10:
                od_drop_val = None
            if abs(flank_angle_deg - std_theta) < 1e-8:
                flank_angle_deg = None

            res = G.solve_groove(
                pitch, p['teeth'],
                clearance=p['clearance_ratio'] * pitch,
                r_bt_ratio=r_bt_ratio,
                flank_angle_deg=flank_angle_deg,
                od_drop=od_drop_val,
                depth_ratio=None if p.get('depth_ratio') == 0 else p.get('depth_ratio'),
                tip_fillet=p.get('tip_fillet'))
        except Exception as err:
            return None, 'Geometry solver failed: {0}'.format(err)
        if not res.ok:
            return None, res.message
        if res is not None:
            res.target_plane = p.get('target_plane')
            res.center_point = p.get('center_point')
        return res, ''

    # ------------------------------------------------------------------
    # Refresh
    # ------------------------------------------------------------------

    def update(self, read_only=True):
        """Refresh dependent controls and the numeric summary."""
        if self._suppress:
            return
        self._suppress = True
        try:
            self._refresh_enabled()
            self._refresh_text()
        finally:
            self._suppress = False

    def _refresh_enabled(self):
        fid = self.current_family()
        if fid != getattr(self, '_last_family', None):
            self._fill_models(self.el[ID_MODEL], fid)
            self._last_family = fid
        implemented = P.is_implemented(fid)
        self.el[ID_MODEL].isEnabled = implemented and bool(P.model_ids(fid))

        gt_mode = fid == 'GT'
        fixed_count = self.el[ID_GT_SAMPLING].listItems.item(1).isSelected
        for input_id in (ID_GT_SAMPLING, ID_GT_SAMPLES, ID_GT_TOLERANCE, ID_GT_HINT):
            self.el[input_id].isVisible = gt_mode
        self.el[ID_GT_SAMPLING].isEnabled = gt_mode
        self.el[ID_GT_SAMPLES].isEnabled = gt_mode and fixed_count
        self.el[ID_GT_TOLERANCE].isEnabled = gt_mode and not fixed_count
        self.el[ID_COMPACT_GT].isEnabled = gt_mode
        self.el[ID_FALLBACK].isEnabled = not (gt_mode and self.el[ID_COMPACT_GT].value)
        self.el[ID_PITCH_AUTO].isEnabled = not gt_mode
        if gt_mode:
            self.el[ID_PITCH_AUTO].value = True
        for input_id in (ID_RBT, ID_THETA, ID_CLEAR, ID_ODDROP, ID_DEPTH, ID_TIP_FILLET):
            self.el[input_id].isEnabled = implemented and not gt_mode
        pitch_auto = self.el[ID_PITCH_AUTO].value
        self.el[ID_PITCH].isEnabled = not pitch_auto
        if pitch_auto:
            mid = self.current_model()
            p = P.pitch_mm(mid) if mid else None
            if p:
                _set_value_input(self.el[ID_PITCH], '{0:.2f} mm'.format(p), p / 10.0)

        # Set the tooth count range for the selected size.
        mid = self.current_model()
        m = P.model(fid, mid) if mid else None
        if m:
            zmin = m.get('z_min', 6)
            zmax = m.get('z_max', 400)
            try:
                cur = int(self.el[ID_TEETH].value)
            except Exception:
                cur = 20
            if cur < zmin:
                self.el[ID_TEETH].value = zmin
            elif cur > zmax:
                self.el[ID_TEETH].value = zmax

        # When the size changes, refresh the recommended values for that size.
        if (fid, mid, self.el[ID_PITCH].value) != getattr(self, '_last_spec_key', None):
            p = P.pitch_mm(mid) if pitch_auto and mid else self.el[ID_PITCH].value * 10.0
            if not p:
                try:
                    p = self.el[ID_PITCH].value * 10.0
                except Exception:
                    p = 3.0
            if p and p > 0 and not gt_mode:
                spec = G.get_htd_spec(p)
                _set_value_input(self.el[ID_TIP_FILLET], '{0:.12g} mm'.format(spec['rt']), spec['rt'] / 10.0)
                _set_value_input(self.el[ID_RBT], '{0:.12g}'.format(spec['rb'] / p), spec['rb'] / p)
                _set_value_input(self.el[ID_ODDROP], '{0:.12g}'.format(spec['u'] * 2.0 / p), spec['u'] * 2.0 / p)
                theta_deg = spec.get('beta', 7.0) * 2.0
                _set_value_input(self.el[ID_THETA], '{0:g} deg'.format(theta_deg), math.radians(theta_deg))
            self._last_model_mid = mid
            self._last_spec_key = (fid, mid, self.el[ID_PITCH].value)

    def _refresh_text(self):
        res, err = self.solve()
        self.last_result = res
        self.last_error = err

        if res is None:
            self.el[ID_SUMMARY].text = 'Geometry could not be solved:\n{0}'.format(err)
            self.el[ID_STATS].text = ''
            self.el[ID_WARN].text = ''
            return

        if self.current_family() == 'GT':
            smooth = bool(res.smooth_curves) and self.el[ID_COMPACT_GT].value
            self.el[ID_SUMMARY].text = '\n'.join(
                '{0} = {1} {2}'.format(*row) for row in _gt_rows(res, self.read())[:10])
            self.el[ID_STATS].text = (
                'Theoretical conjugate groove with zero machining clearance. Production grooves may differ.\n'
                '{0} interpolation points per tooth. Curve error bound: {1:g} mm\n'
                'Estimated output: {2} sketch curves'.format(
                    res.smooth_samples_per_tooth if smooth else res.samples_per_tooth,
                    res.smooth_error_bound if smooth else res.approximation_tolerance,
                    (2 * len(res.smooth_curves) + 1) * res.teeth if smooth else len(G.closed_chain(res))))
            self.el[ID_WARN].text = '\n'.join(res.warnings)
            return

        fit = G.belt_fit(res)
        lines = [
            'Pitch p = {0:.4f} mm      Teeth z = {1}'.format(res.pitch, res.teeth),
            'Pitch diameter Dp = {0:.4f} mm'.format(res.pitch_diameter),
            'Outside diameter Do = {0:.4f} mm   (= Dp − {1:.4f})'.format(
                res.outer_diameter, res.pitch_diameter - res.outer_diameter),
            'Root diameter Dr = {0:.4f} mm'.format(res.root_diameter),
            'Groove depth h = {0:.4f} mm      Groove width s = {1:.4f} mm'.format(
                res.groove_depth, 2.0 * res.groove_half_width),
            'Tooth tip width = {0:.4f} mm      Circular pitch = {1:.4f} mm'.format(
                res.tip_width, res.pitch),
            'Groove root radius R = {0:.4f} mm      Profile angle 2β ≈ {1:.1f}° (reference)'.format(
                res.bottom_arc.radius, res.theta_deg),
            'Tooth tip fillet r_t = {0:.4f} mm      Pitch line offset δ = {1:.4f} mm'.format(
                res.r_tip if res.r_tip is not None else 0.0,
                (res.pitch_diameter - res.outer_diameter) / 2.0),
        ]
        self.el[ID_SUMMARY].text = '\n'.join(lines)

        per_t = len(G.closed_chain(res)) // res.teeth
        self.el[ID_STATS].text = (
            'Nominal tooth tip clearance: {0:.5f} mm (extra: {1:.5f} mm)\n'
            'Full profile compliance and dynamic meshing remain unverified.\n'
            'Profile segments = {2} (= {3} × teeth)'.format(
                fit['tip_gap'], res.clearance,
                per_t * res.teeth, per_t))

        warns = list(res.warnings) + [w[1] for w in fit['warnings']]
        if warns:
            self.el[ID_WARN].text = 'Warnings:\n' + '\n'.join(
                '• ' + w for w in warns[:4])
        else:
            self.el[ID_WARN].text = ''

    # ------------------------------------------------------------------
    # Validate
    # ------------------------------------------------------------------

    def validate(self):
        """Return (ok, message) after checking input ranges."""
        for inp in self.el.values():
            if getattr(inp, 'isEnabled', True) and not getattr(inp, 'isValidExpression', True):
                return False, 'Invalid parameter expression: {0}'.format(inp.name)
        p = self.read()
        if not p['sketch_name'] or not p['sketch_name'].strip():
            return False, 'Enter a sketch name.'

        pitch = p.get('pitch')
        if pitch is None or pitch <= 0:
            return False, 'Pitch must be greater than 0 mm.'
        if pitch > 200.0:
            return False, 'Pitch exceeds 200 mm.'

        teeth = p.get('teeth', 0)
        if teeth < 3:
            return False, 'At least 3 teeth are required.'
        if teeth > 1000:
            return False, 'Tooth count exceeds 1000.'

        if p['family'] == 'GT':
            res, err = self.solve(p)
            return res is not None, err

        clearance = p.get('clearance_ratio', 0.0)
        if clearance < 0:
            return False, 'Per-side clearance ratio must be nonnegative.'
        if clearance > 1.0:
            return False, 'Per-side clearance is too large. Use a ratio between 0.0 and 0.3.'

        od_drop = p.get('od_drop_ratio', 0.0)
        if od_drop < 0:
            return False, 'Outside diameter reduction ratio must be nonnegative.'
        if od_drop > 2.0:
            return False, 'Outside diameter reduction is too large.'

        r_bt_ratio = p.get('r_bt_ratio')
        if r_bt_ratio is not None and r_bt_ratio < 0:
            return False, 'Groove root radius ratio must be nonnegative.'

        theta_deg = p.get('theta_deg', 14.0)
        if theta_deg <= 0 or theta_deg >= 90:
            return False, 'Groove profile angle must be between 0° and 90°.'

        tip_fillet = p.get('tip_fillet', 0.0)
        if tip_fillet < 0:
            return False, 'Tooth tip fillet radius must be nonnegative.'

        res, err = self.solve(p)
        if res is None:
            return False, err

        return True, ''


# ---------------------------------------------------------------------------
# Summary for the Fusion Text Commands window and design attributes
# ---------------------------------------------------------------------------

def summary_text(result, opts, messages):
    """Create a plain-text generation summary for display and design attributes."""
    if getattr(result, 'profile_chain', None) is not None:
        lines = ['Timing Pulley Generator — Generation Summary']
        lines.extend('{0}: {1} {2}'.format(*row) for row in _gt_rows(result, opts))
        lines.append('Parameters')
        lines.extend('  {0} = {1}'.format(k, opts[k]) for k in sorted(opts))
        lines.extend(str(m) for m in messages)
        return '\n'.join(lines)
    fit = G.belt_fit(result)
    lines = []
    lines.append('Timing Pulley Generator — Generation Summary')
    lines.append('=' * 46)
    lines.append('Profile family    : {0}'.format(opts.get('family', '')))
    lines.append('Size              : {0}'.format(opts.get('model', '')))
    lines.append('Pitch p           : {0:.4f} mm'.format(result.pitch))
    lines.append('Tooth count z     : {0}'.format(result.teeth))
    lines.append('-' * 46)
    lines.append('Pitch diameter Dp : {0:.4f} mm'.format(result.pitch_diameter))
    lines.append('Outside dia. Do   : {0:.4f} mm'.format(result.outer_diameter))
    lines.append('Root diameter Dr  : {0:.4f} mm'.format(result.root_diameter))
    lines.append('Groove depth h    : {0:.4f} mm'.format(result.groove_depth))
    lines.append('Tooth tip width   : {0:.4f} mm'.format(result.tip_width))
    lines.append('-' * 46)
    lines.append('Belt tooth tip R  : {0:.4f} mm'.format(result.r_bt))
    lines.append('Belt tooth flank R: {0:.4f} mm'.format(result.r_bf))
    lines.append('Groove root R     : {0:.4f} mm'.format(
        result.bottom_arc.radius if result.bottom_arc else 0.0))
    lines.append('Tooth tip fillet rt: {0:.4f} mm'.format(
        result.r_tip if result.r_tip is not None else 0.0))
    lines.append('Groove angle      : ≈{0:.1f}° (reference)'.format(result.theta_deg))
    lines.append('-' * 46)
    lines.append('Per-side clearance: {0:.4f} mm'.format(result.clearance))
    lines.append('Tooth tip clearance: {0:.5f} mm'.format(fit['tip_gap']))
    lines.append('Comparison        : Root +{0:.5f}, center shift {1:.5f}, flank R +{2:.5f}'
                 .format(fit['bottom_excess'], fit['center_shift'],
                         fit['flank_radius_excess']))
    lines.append('Check scope       : Nominal dimensions only. Full profile interference and dynamic meshing remain unverified.')
    for warning in result.warnings:
        lines.append('Warning           : ' + warning)
    lines.append('-' * 46)
    lines.append('Parameters')
    for k in sorted(opts.keys()):
        lines.append('  {0:<18}= {1}'.format(k, opts[k]))
    if messages:
        lines.append('-' * 46)
        lines.append('Processing Details')
        for m in messages:
            lines.append('  ' + m)
    return '\n'.join(lines)


def param_rows(result, opts):
    """Return rows for CSV and table exports."""
    if getattr(result, 'profile_chain', None) is not None:
        return _gt_rows(result, opts)
    fit = G.belt_fit(result)
    rows = [
        ('Profile Family', opts.get('family', ''), ''),
        ('Size', opts.get('model', ''), ''),
        ('Pitch', '{0:.6f}'.format(result.pitch), 'mm'),
        ('Teeth', str(result.teeth), ''),
        ('Pitch Diameter', '{0:.6f}'.format(result.pitch_diameter), 'mm'),
        ('Outside Diameter', '{0:.6f}'.format(result.outer_diameter), 'mm'),
        ('Root Diameter', '{0:.6f}'.format(result.root_diameter), 'mm'),
        ('Groove Depth', '{0:.6f}'.format(result.groove_depth), 'mm'),
        ('Groove Opening', '{0:.6f}'.format(2.0 * result.groove_half_width), 'mm'),
        ('Tooth Tip Width', '{0:.6f}'.format(result.tip_width), 'mm'),
        ('Belt Tooth Tip Radius', '{0:.6f}'.format(result.r_bt), 'mm'),
        ('Belt Tooth Flank Radius', '{0:.6f}'.format(result.r_bf), 'mm'),
        ('Groove Root Radius', '{0:.6f}'.format(
            result.bottom_arc.radius if result.bottom_arc else 0.0), 'mm'),
        ('Groove Flank Radius', '{0:.6f}'.format(
            result.flank_arc.radius if result.flank_arc else 0.0), 'mm'),
        ('Per-Side Clearance', '{0:.6f}'.format(result.clearance), 'mm'),
        ('Tooth Tip Clearance', '{0:.6f}'.format(fit['tip_gap']), 'mm'),
        ('Groove Root Radius Difference', '{0:.6f}'.format(fit['bottom_excess']), 'mm'),
        ('Groove Root Center Offset', '{0:.6f}'.format(fit['center_shift']), 'mm'),
        ('Flank Arc Excess', '{0:.6f}'.format(fit['flank_radius_excess']), 'mm'),
        ('Flank Angle', '{0:.4f}'.format(result.theta_deg), 'deg'),
        ('Tooth Tip Fillet Radius', '{0:.6f}'.format(result.r_tip), 'mm'),
        ('Outside Diameter Reduction Ratio', '{0:.6f}'.format(result.od_drop / result.pitch), ''),
        ('Tooth Tip Radius Ratio', '{0:.6f}'.format(result.r_bt_ratio), ''),
        ('Check Scope', 'Nominal dimension comparison. Full meshing remains unverified.', ''),
    ]
    return rows


def _gt_rows(result, opts):
    """Report GT solver results using GT-specific metrics."""
    smooth = bool(result.smooth_curves) and opts.get('compact_gt', True)
    return [
        ('Profile Family', 'Theoretical GT Conjugate', ''),
        ('Size', opts.get('model', ''), ''),
        ('Pitch', '{0:.6f}'.format(result.pitch), 'mm'),
        ('Teeth', str(result.teeth), ''),
        ('Pitch Diameter', '{0:.6f}'.format(result.pitch_diameter), 'mm'),
        ('Outside Diameter', '{0:.6f}'.format(result.outer_diameter), 'mm'),
        ('Root Diameter', '{0:.6f}'.format(result.root_diameter), 'mm'),
        ('Groove Depth', '{0:.6f}'.format(result.groove_depth), 'mm'),
        ('Tooth Tip Outside Arc Length', '{0:.6f}'.format(result.tip_width), 'mm'),
        ('Pitch Line Differential', '{0:.6f}'.format(result.od_drop / 2.0), 'mm'),
        ('Machining Clearance', '0 (Theoretical Model)', 'mm'),
        ('Sampling Mode', 'Fixed Point Count' if result.sampling_mode == 'point_count' else 'Automatic by Error Limit', ''),
        ('Curve Type', 'C2-Continuous Cubic NURBS' if smooth else 'Sampled Polyline', ''),
        ('Interpolation Points per Tooth', result.smooth_samples_per_tooth if smooth else result.samples_per_tooth, ''),
        ('Curve Error Bound', '{0:.9f}'.format(
            result.smooth_error_bound if smooth else result.approximation_tolerance), 'mm'),
        ('Polyline and Outside Arc Segments', len(G.closed_chain(result)), ''),
        ('Calculation Method', str(result.standard_note), ''),
        ('Reference', str(result.source), ''),
        ('Scope Limits', 'Theoretical profile with no production tolerances or dynamic deformation compensation.', ''),
    ]


def write_csv(path, rows):
    """Export the parameter table as CSV with a UTF-8 BOM for Excel."""
    with open(path, 'w', encoding='utf-8-sig', newline='') as fh:
        writer = csv.writer(fh)
        writer.writerow(('Parameter', 'Value', 'Unit'))
        writer.writerows(rows)
    return path
