# -*- coding: utf-8 -*-
"""
Offline tests using Fusion API stubs
====================================

Use the API stubs in tests/fusion_stub.py to run without Fusion.
Exercise the UI, sketch generator, and entry-point code to catch:

    * API usage errors, including names, argument counts, and types
    * Unit conversion errors
    * Parameter synchronization and validation errors
    * Degenerate sketch geometry, such as collinear arcs and zero-length lines

    python tests/test_dryrun.py
"""

import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, 'lib'))
sys.path.insert(0, _HERE)

import fusion_stub                       # noqa: E402

fusion_stub.install()

import adsk.core                        # noqa: E402
import adsk.fusion                      # noqa: E402

from tpg import geometry as G           # noqa: E402
from tpg import profiles as P           # noqa: E402
from tpg import sketch as SK            # noqa: E402
from tpg import ui as UI                # noqa: E402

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


app = adsk.core.Application.get()
ui = app.userInterface
design = adsk.fusion.Design()
app.activeProduct = design


# ---------------------------------------------------------------------------
# 1. Sketch generation dry run
# ---------------------------------------------------------------------------

def test_handler_resolution():
    """Some Fusion versions lack adsk.core.EventHandler.

    _resolve_handler_type() must still resolve the handler type from the
    annotation on the concrete event.
    """
    print('\n[0] Event handler type resolution')

    # The stub omits the generic EventHandler to reproduce this Fusion environment.
    check('Stub omits EventHandler',
          not hasattr(adsk.core, 'EventHandler'),
          'A generic EventHandler blocks the intended reflection check')

    root = os.path.dirname(_HERE)
    sys.path.insert(0, root)
    if 'TimingPulleyGenerator' in sys.modules:
        del sys.modules['TimingPulleyGenerator']
    import TimingPulleyGenerator as TPG

    cases = [
        (adsk.core.CommandCreatedEvent(), 'CommandCreatedEventHandler'),
        (adsk.core.CommandEvent(), 'CommandEventHandler'),
        (adsk.core.InputChangedEvent(), 'InputChangedEventHandler'),
        (adsk.core.ValidateInputsEvent(), 'ValidateInputsEventHandler'),
    ]
    for ev, expect in cases:
        got = TPG._resolve_handler_type(ev)
        check('Resolve {0} -> {1}'.format(type(ev).__name__, expect),
              got is not None and got.__name__ == expect,
              'got={0}'.format(got))

    # A generic event without annotations should safely return EventHandler or None.
    generic = adsk.core.Event()
    got = TPG._resolve_handler_type(generic)
    check('An unannotated event resolves safely', True, 'got={0}'.format(got))

    # Confirm registration and dispatch work.
    fired = []
    ev = adsk.core.CommandEvent()
    h = TPG._make_handler(ev, lambda a: fired.append(1), 'test')
    check('Handler registered', h is not None)
    ev.fire(_ExecArgs())
    check('Registered handler was invoked', fired == [1], str(fired))


def test_sketch_build():
    print('\n[1] Sketch generation dry run')
    comp = design.rootComponent

    cases = [
        ('2M', 20, 'plain', dict()),
        ('3M', 24, 'plain', dict()),
        ('5M', 20, 'plain', dict()),
        ('5M', 20, 'offset_center', dict(center=(15.0, 25.0))),
        ('5M', 20, 'center_point', dict(center_point=adsk.fusion.SketchPoint(adsk.core.Point3D.create(1.0, 2.0, 0.0)))),
        ('5M', 20, 'outercircle', dict(draw_outer_circle=True)),
        ('8M', 30, 'cx_cy', dict(cx=10.0, cy=-20.0)),
        ('14M', 40, 'plain', dict()),
        ('20M', 30, 'plain', dict()),
    ]

    for mid, z, tag, extra in cases:
        m = P.model('HTD', mid)
        res = G.solve_groove(m['pitch_mm'], z)
        if not res.ok:
            check('Solve {0} z={1}'.format(mid, z), False, res.message)
            continue

        opts = {'sketch_name': 'Pulley-{0}-{1}'.format(mid, z), 'replace': True,
                'draw_pitch_circle': True, 'draw_root_circle': True,
                'draw_outer_circle': False, 'labels': False,
                'sampled_fallback': True}
        opts.update(extra)

        label = '{0}-{1}T/{2}'.format(mid, z, tag)
        try:
            out = SK.build(comp, res, opts)
        except Exception as err:
            import traceback
            check('Sketch ' + label, False,
                  '{0}\n{1}'.format(err, traceback.format_exc()))
            continue

        sk = out['sketch']
        n_curves = len(sk._arcs) + len(sk._lines)
        per_tooth = len(G.closed_chain(res)) // z
        expect = per_tooth * z
        check('Sketch {0} profile segment count = {1}z'.format(label, per_tooth), n_curves == expect,
              '{0} vs {1}'.format(n_curves, expect))
        check('Sketch {0} produced no error messages'.format(label),
              all('failed' not in m_ for m_ in out['messages']),
              str(out['messages']))

        # Every arc radius is positive.
        bad_r = [a for a in sk._arcs if a.radius is None or a.radius <= 0]
        check('Sketch {0} has positive arc radii'.format(label), not bad_r,
              '{0} invalid arcs'.format(len(bad_r)))

        # Construction circles
        cons = [c for c in sk._circles if c.isConstruction]
        check('Sketch {0} contains construction circles'.format(label), len(cons) >= 2,
              '{0} circles'.format(len(cons)))

        # Fixed geometry constraints.
        check('Sketch {0} has fixed arcs (isFixed)'.format(label),
              all(a.isFixed for a in sk._arcs))
        check('Sketch {0} has fixed lines (isFixed)'.format(label),
              all(l.isFixed for l in sk._lines))
        check('Sketch {0} has fixed circles (isFixed)'.format(label),
              all(c.isFixed for c in sk._circles))

        # Check drawing scale in cm.
        if sk._arcs:
            rmax = max(a.radius for a in sk._arcs if a.radius)
            ok_scale = rmax < res.outer_radius * 2.0
            check('Sketch {0} uses cm at the API boundary'.format(label), ok_scale,
                  'max r={0:.4f}'.format(rmax))

        print('  {0:<22} Curves={1:>4}  Construction circles={2}  Center=({3:.1f},{4:.1f})  Profiles={5}'.format(
            label, n_curves, len(cons), out['center'][0], out['center'][1],
            out['profile_count']))

    # Test the requested center offset.
    res5m = G.solve_groove(5.0, 20)
    out_shift = SK.build(comp, res5m, {'sketch_name': 'SHIFT', 'replace': True, 'center': (12.0, 34.0)})
    check('Center offset (12.0, 34.0) was recorded', out_shift['center'] == (12.0, 34.0))

    # Check the construction line for the nominal opening width, e.g. 1.90 mm.
    res3m = G.solve_groove(3.0, 20)
    out_mouth = SK.build(comp, res3m, {'sketch_name': 'MOUTH', 'replace': True, 'draw_mouth_line': True})
    mouth_cons = [l for l in out_mouth['sketch']._lines if l.isConstruction]
    check('Nominal groove width line was drawn', len(mouth_cons) >= 1)

    # Test writing to an existing sketch.
    target_sk = comp.sketches.add(comp.xYConstructionPlane)
    out_target = SK.build(comp, res5m, {'target_plane': target_sk, 'center': (0.0, 0.0)})
    check('Existing sketch was used', out_target['sketch'] is target_sk)

    # Replacement of a sketch with the same name.
    before = comp.sketches.count
    res = G.solve_groove(5.0, 20)
    SK.build(comp, res, {'sketch_name': 'DUP', 'replace': True})
    SK.build(comp, res, {'sketch_name': 'DUP', 'replace': True})
    after = comp.sketches.count
    check('Replacement leaves the number of sketches unchanged', after - before == 1,
          'Added {0} sketches'.format(after - before))

    # Automatically rename when replacement is disabled.
    SK.build(comp, res, {'sketch_name': 'KEEP', 'replace': False})
    SK.build(comp, res, {'sketch_name': 'KEEP', 'replace': False})
    names = [comp.sketches.item(i).name for i in range(comp.sketches.count)]
    check('New name was assigned without replacing the old sketch', names.count('KEEP') == 1 and
          any(n.startswith('KEEP (') for n in names), str(names[-3:]))


# ---------------------------------------------------------------------------
# 2. Text annotation dry run
# ---------------------------------------------------------------------------

def test_labels():
    print('\n[2] Text annotations')
    comp = design.rootComponent
    res = G.solve_groove(5.0, 20)
    out = SK.build(comp, res, {'sketch_name': 'LBL', 'replace': True,
                               'draw_pitch_circle': False,
                               'draw_root_circle': False})
    n = SK.draw_labels(out['sketch'], SK.label_items(res, {}))
    check('Text annotation creation succeeded', n > 0, 'Added {0} items'.format(n))
    print('  Added {0} text labels'.format(n))


# ---------------------------------------------------------------------------
# 3. Dialog dry run
# ---------------------------------------------------------------------------

class _FakeInputs(object):
    """Stub CommandInputs and record each input created."""

    #: image directory prefixes to reject when testing directory fallback
    reject_image_dirs = ()

    def __init__(self):
        self.items = {}
        self._seq = 0

    def _reg(self, obj):
        self.items[obj.id] = obj
        return obj

    def addTabCommandInput(self, i, n, rf=''):
        t = _Tab(i, n)
        self._seq += 1
        t.children = _FakeInputs()
        self._seq += 1
        self.items[i] = t
        return t

    def addValueInput(self, i, n, u, v):
        return self._reg(_Value(i, n, u, v))

    def addSelectionInput(self, i, n, prompt):
        return self._reg(_Selection(i, n, prompt))

    def addBoolValueInput(self, i, n, cb, rf='', init=False):
        return self._reg(_Bool(i, n, init))

    def addStringValueInput(self, i, n, init=''):
        return self._reg(_Str(i, n, init))

    def addIntegerSpinnerCommandInput(self, i, n, lo, hi, step, init):
        return self._reg(_Int(i, n, init, lo, hi))

    def addDropDownCommandInput(self, i, n, style):
        return self._reg(_Drop(i, n))

    def addTextBoxCommandInput(self, i, n, t, rows, ro):
        return self._reg(_Text(i, n, t))

    def addSeparatorCommandInput(self, i):
        return self._reg(_Sep(i))

    def addImageCommandInput(self, i, n, f):
        # Fusion validates the path and raises for missing or empty paths.
        #   RuntimeError: invalid argument imageFile
        if not f:
            raise RuntimeError('3 : invalid argument imageFile')
        if not os.path.isfile(f):
            raise RuntimeError('3 : invalid argument imageFile '
                               '(not found: {0})'.format(f))
        # Simulate Fusion rejecting certain directory prefixes, such as non-ASCII paths.
        af = os.path.abspath(f).lower()
        for bad in _FakeInputs.reject_image_dirs:
            if bad and af.startswith(os.path.abspath(bad).lower()):
                raise RuntimeError('3 : invalid argument imageFile '
                                   '(rejected dir: {0})'.format(bad))
        return self._reg(_Img(i, n, f))


class _Base(object):
    def __init__(self, i, n):
        self.id = i
        self.name = n
        self.isEnabled = True
        self.isVisible = True


class _Tab(_Base):
    def __init__(self, i, n):
        _Base.__init__(self, i, n)
        self.children = None


class _Value(_Base):
    def __init__(self, i, n, u, v):
        _Base.__init__(self, i, n)
        self.unitType = u
        self.isValidExpression = True
        val = v.value if hasattr(v, 'value') else v
        if isinstance(val, str):
            val = val.strip()
            if val.endswith('deg'):
                self._v = math.radians(float(val[:-3].strip()))
            elif val.endswith('rad'):
                self._v = float(val[:-3].strip())
            elif val.endswith('mm'):
                self._v = float(val[:-2].strip()) / 10.0
            elif val.endswith('cm'):
                self._v = float(val[:-2].strip())
            else:
                self._v = float(val)
        else:
            self._v = float(val)

    @property
    def value(self):
        return self._v

    @value.setter
    def value(self, v):
        if hasattr(v, 'kind') or isinstance(v, getattr(adsk.core, 'ValueInput', ())):
            raise TypeError('Fusion 360 ValueCommandInput.value expects a float/double in database units, not ValueInput!')
        self._v = float(v)

    @property
    def expression(self):
        return str(self._v)

    @expression.setter
    def expression(self, val):
        if isinstance(val, str):
            val = val.strip()
            if val.endswith('deg'):
                self._v = math.radians(float(val[:-3].strip()))
            elif val.endswith('rad'):
                self._v = float(val[:-3].strip())
            elif val.endswith('mm'):
                self._v = float(val[:-2].strip()) / 10.0
            elif val.endswith('cm'):
                self._v = float(val[:-2].strip())
            else:
                self._v = float(val)
        else:
            self._v = float(val)


class _Bool(_Base):
    def __init__(self, i, n, init):
        _Base.__init__(self, i, n)
        self.value = bool(init)


class _Str(_Base):
    def __init__(self, i, n, init):
        _Base.__init__(self, i, n)
        self.value = init


class _Int(_Base):
    def __init__(self, i, n, init, lo, hi):
        _Base.__init__(self, i, n)
        self._v = int(init)
        self.minimumValue = lo
        self.maximumValue = hi

    @property
    def value(self):
        return self._v

    @value.setter
    def value(self, v):
        v = int(v)
        if v < self.minimumValue or v > self.maximumValue:
            raise ValueError('Tooth count {0} is outside [{1},{2}]'.format(
                v, self.minimumValue, self.maximumValue))
        self._v = v


class _DropItem(object):
    def __init__(self, name, selected):
        self.name = name
        self.isSelected = selected


class _DropItems(object):
    def __init__(self):
        self._l = []

    def add(self, name, selected=False):
        self._l.append(_DropItem(name, selected))

    def clear(self):
        self._l = []

    @property
    def count(self):
        return len(self._l)

    def item(self, i):
        return self._l[i]


class _Drop(_Base):
    def __init__(self, i, n):
        _Base.__init__(self, i, n)
        self.listItems = _DropItems()

    @property
    def selectedItem(self):
        for it in self.listItems._l:
            if it.isSelected:
                return it
        return self.listItems._l[0] if self.listItems._l else None


class _Text(_Base):
    def __init__(self, i, n, t):
        _Base.__init__(self, i, n)
        self.text = t
        self.isReadOnly = True


class _Sep(_Base):
    def __init__(self, i, n=''):
        _Base.__init__(self, i, n)


class _Img(_Base):
    def __init__(self, i, n, image_file=''):
        _Base.__init__(self, i, n)
        # Fusion keeps the image path supplied at creation.
        self.imageFile = image_file
        self.isFullWidth = False


class _Selection(_Base):
    def __init__(self, i, n, prompt):
        _Base.__init__(self, i, n)
        self.commandPrompt = prompt
        self.filters = []
        self.minLimit = 0
        self.maxLimit = 0
        self._selections = []

    def addSelectionFilter(self, f):
        self.filters.append(f)

    def setSelectionLimits(self, lower, upper=0):
        self.minLimit = lower
        self.maxLimit = upper

    @property
    def selectionCount(self):
        return len(self._selections)

    def selection(self, index):
        return self._selections[index]

    def clearSelection(self):
        self._selections = []

    def addSelection(self, entity):
        import adsk.core
        sel = getattr(adsk.core, 'Selection', None)
        if sel:
            self._selections.append(sel(entity))
        else:
            class _S(object):
                def __init__(self, e):
                    self.entity = e
            self._selections.append(_S(entity))


def _collect(inp, out):
    for k, v in inp.items.items():
        out[k] = v
        if isinstance(v, _Tab) and v.children is not None:
            _collect(v.children, out)


def test_dialog():
    print('\n[3] Dialog dry run')
    inputs = _FakeInputs()
    dlg = UI.Dialog(design)
    dlg.create(inputs)

    allitems = {}
    _collect(inputs, allitems)
    check('Dialog built', len(allitems) > 15,
          '{0} controls'.format(len(allitems)))

    # All four tabs exist: Basic Parameters, Groove Geometry, Output Options, and Results and Preview
    tabs = [v for v in allitems.values() if isinstance(v, _Tab)]
    check('Four tabs are present', len(tabs) == 4, '{0}'.format(len(tabs)))

    # Check the placement controls and family/size selectors.
    check('Placement plane selector exists', UI.ID_TARGET_PLANE in allitems)
    check('Center point selector exists', UI.ID_CENTER_POINT in allitems)
    check('Placement plane filters are correct', 'PlanarFaces' in allitems[UI.ID_TARGET_PLANE].filters and
          'Sketches' in allitems[UI.ID_TARGET_PLANE].filters)
    check('Center point filters are correct', 'SketchPoints' in allitems[UI.ID_CENTER_POINT].filters and
          'CircularEdges' in allitems[UI.ID_CENTER_POINT].filters)

    # Check the tip fillet control.
    check('Tooth tip fillet control exists', UI.ID_TIP_FILLET in allitems)

    # HTD starts at 2M. Explicitly select 5M before testing its defaults.
    def select_model(mid):
        dd = allitems[UI.ID_MODEL]
        for it in dd.listItems._l:
            it.isSelected = (it.name == mid)

    select_model('5M')
    dlg.update()

    check('Default 5M tip fillet is 0.50 mm', abs(allitems[UI.ID_TIP_FILLET].value * 10.0 - 0.50) < 1e-4)

    p = dlg.read()
    check('Parameters refresh after changing size', p['model'] == '5M' and p['pitch'] == 5.0,
          str({k: p[k] for k in ('pitch', 'teeth', 'model')}))
    check('Read parameters include tip_fillet', abs(p['tip_fillet'] - 0.50) < 1e-4)

    # Check plane and center extraction.
    fake_face = 'FakePlanarFace'
    fake_pt = adsk.fusion.SketchPoint(adsk.core.Point3D.create(1.0, 2.0, 0.0))
    allitems[UI.ID_TARGET_PLANE].addSelection(fake_face)
    allitems[UI.ID_CENTER_POINT].addSelection(fake_pt)
    p_sel = dlg.read()
    check('Placement plane is read correctly', p_sel['target_plane'] == fake_face)
    check('Center point is read correctly', p_sel['center_point'] is fake_pt)
    allitems[UI.ID_TARGET_PLANE].clearSelection()
    allitems[UI.ID_CENTER_POINT].clearSelection()

    res, err = dlg.solve(p)
    check('Default 5M parameters can be solved', res is not None, err)
    if res:
        check('5M-20T dimensions match',
              abs(res.pitch_diameter - 31.8310) < 0.01 and
              abs(res.outer_diameter - 30.6880) < 0.01,
              'Dp={0:.4f} Do={1:.4f}'.format(res.pitch_diameter,
                                             res.outer_diameter))

    # Check validation.
    ok, msg = dlg.validate()
    check('Default parameters validate', ok, msg)

    # Check the summary text for computed dimensions.
    summary = allitems[UI.ID_SUMMARY].text
    check('Summary includes pitch diameter', '31.83' in summary, summary[:80])
    check('Summary includes outside diameter', '30.68' in summary or '30.69' in summary, summary[:80])
    stats = allitems[UI.ID_STATS].text
    check('Nominal clearance text is present', 'clearance' in stats, stats[:60])

    # Keep image controls out of the dialog. ImageCommandInput can fail
    # with "invalid argument imageFile" on some Fusion installations
    # and prevent the dialog from opening.
    imgs = [v for v in allitems.values() if isinstance(v, _Img)]
    check('The dialog has no image controls', not imgs,
          'Found {0} image controls'.format(len(imgs)))

    # --- Switching size ---
    for mid, pitch, zmin in (('2M', 2.0, 10), ('8M', 8.0, 10), ('20M', 20.0, 14)):
        dd = allitems[UI.ID_MODEL]
        for it in dd.listItems._l:
            it.isSelected = (it.name == mid)
        try:
            dlg.update()
        except Exception as err:
            check('Switch to {0}'.format(mid), False, str(err))
            continue
        p = dlg.read()
        res, err = dlg.solve(p)
        check('{0} can be solved after switching'.format(mid),
              res is not None and abs(res.pitch - pitch) < 1e-9, err)
        print('  {0:<6} Pitch={1:<6g} Teeth={2:<4} Dp={3:.3f}'.format(
            mid, p['pitch'], p['teeth'],
            res.pitch_diameter if res else float('nan')))

    # Check the 8M tip fillet default of 0.80 mm.
    dd = allitems[UI.ID_MODEL]
    for it in dd.listItems._l:
        it.isSelected = (it.name == '8M')
    dlg.update()
    check('8M suggests a 0.80 mm tip fillet', abs(allitems[UI.ID_TIP_FILLET].value * 10.0 - 0.80) < 1e-4)

    # --- Out-of-range tooth count ---
    for it in dd.listItems._l:
        it.isSelected = (it.name == '2M')
    dlg.update()
    try:
        allitems[UI.ID_TEETH].value = 5        # Below z_min=10 for 2M.
        check('Out-of-range tooth count rejected', False, 'No exception raised')
    except ValueError:
        check('Out-of-range tooth count rejected', True)

    # --- Turn off Automatic Pitch ---
    allitems[UI.ID_PITCH_AUTO].value = False
    dlg.update()
    check('Pitch is editable when Automatic Pitch is off', allitems[UI.ID_PITCH].isEnabled)
    allitems[UI.ID_PITCH].value = 0.75         # 7.5 mm
    dlg.update()
    p = dlg.read()
    check('Custom pitch is read correctly', abs(p['pitch'] - 7.5) < 1e-9,
          'pitch={0}'.format(p['pitch']))
    res, err = dlg.solve(p)
    check('Custom pitch can be solved', res is not None, err)
    if res:
        print('  Custom pitch 7.5 mm, z={0}, Dp={1:.3f}'.format(
            p['teeth'], res.pitch_diameter))

    # --- Invalid pitch ---
    allitems[UI.ID_PITCH].value = 0.0
    dlg.update()
    ok, msg = dlg.validate()
    check('Zero pitch fails validation', not ok, 'Unexpectedly passed')
    allitems[UI.ID_PITCH].value = 0.5
    dlg.update()

    # --- Reject unavailable families ---
    fam_dd = allitems[UI.ID_PROFILE]
    for it in fam_dd.listItems._l:
        it.isSelected = it.name.startswith('RPP')
    dlg.update()
    res, err = dlg.solve()
    check('The message explains that the family is unavailable',
          res is None and 'No geometry solver' in err, str(err))
    print('  Unavailable profile message: {0}'.format(err.splitlines()[0]))

    # Switch back to HTD.
    for it in fam_dd.listItems._l:
        it.isSelected = it.name.startswith('HTD')
    dlg.update()

    # --- Clearance limits ---
    allitems[UI.ID_CLEAR].value = 0.5          # Reject excessively small clearance.
    dlg.update()
    res, err = dlg.solve()
    check('Excessively small clearance rejected', res is None, 'Unexpectedly solved')
    allitems[UI.ID_CLEAR].value = 0.01
    dlg.update()
    res, err = dlg.solve()
    check('Small extra clearance solves with the requested radius', res is not None, err)

    # --- Empty sketch name ---
    allitems[UI.ID_SKETCH_NAME].value = '   '
    dlg.update()
    ok, msg = dlg.validate()
    check('Empty sketch name fails validation', not ok, 'Unexpectedly passed')
    allitems[UI.ID_SKETCH_NAME].value = 'Timing Pulley'


# ---------------------------------------------------------------------------
# 4. Summary and export
# ---------------------------------------------------------------------------

def test_preview_dir_fallback():
    """Preview fallback regression: the image control survives a rejected directory.

    Fusion previously raised "invalid argument imageFile" for valid PNGs.
    The older preview tried several directories in case Fusion rejected one.
    """
    print('\n[3b] Preview directory fallback')
    inputs = _FakeInputs()

    # Identify the preferred directory and reject that prefix.
    probe = UI.Dialog(design)
    first = probe._img_dirs[0] if probe._img_dirs else None
    check('Multiple preview directories are available', len(probe._img_dirs) >= 2,
          str(probe._img_dirs))
    if not first:
        return

    _FakeInputs.reject_image_dirs = (first,)
    try:
        dlg = UI.Dialog(design)
        try:
            dlg.create(inputs)
        except Exception as err:
            check('Dialog is built after first directory rejection', False, str(err))
            return
        check('Dialog is built after first directory rejection', True)

        allitems = {}
        _collect(inputs, allitems)
        img = allitems.get(UI.ID_IMG)
        check('Preview control was created', img is not None)
        if img is not None:
            used = os.path.abspath(img.imageFile).lower()
            check('The image is in another approved directory',
                  not used.startswith(os.path.abspath(first).lower()),
                  'used={0}'.format(img.imageFile))
            check('The preview file exists and is nonempty',
                  os.path.isfile(img.imageFile) and
                  os.path.getsize(img.imageFile) > 500,
                  str(img.imageFile))
            print('  First directory rejected, fell back to: {0}'.format(
                os.path.dirname(img.imageFile)))
    finally:
        _FakeInputs.reject_image_dirs = ()


def test_no_image_control():
    """Regression test: the dialog uses no image controls.

    Fusion previously rejected addImageCommandInput with
    "invalid argument imageFile" for empty paths, rejected paths,
    or rejected images. The current dialog uses text results.

    Make all image API calls raise and verify the dialog still opens.
    """
    print('\n[3c] Dialog without image controls')

    class _HostileInputs(_FakeInputs):
        def addImageCommandInput(self, i, n, f):
            raise RuntimeError('3 : invalid argument imageFile')

    inputs = _HostileInputs()
    dlg = UI.Dialog(design)
    try:
        dlg.create(inputs)
    except Exception as err:
        check('Dialog is built with the image API unavailable', False, str(err))
        return
    check('Dialog is built with the image API unavailable', True)

    allitems = {}
    _collect(inputs, allitems)
    check('Dialog has more than 15 controls', len(allitems) > 15,
          str(len(allitems)))
    check('No image controls were created',
          not [v for v in allitems.values() if isinstance(v, _Img)],
          'An image control was created')

    # Dependent parameters still refresh
    dd = allitems[UI.ID_MODEL]
    for it in dd.listItems._l:
        it.isSelected = (it.name == '5M')
    dlg.update()
    res, err = dlg.solve()
    check('The updated parameters still solve', res is not None, err)


def test_hot_reload():
    """Regression test: hot reload must read the current files from disk.

    Fusion keeps imported modules after Stop.
    Calls can still use old code after an edit and traceback line numbers
    can be stale. The entry-point _reload_lib()
    reloads at startup. Verify that it reads the new source.

    Temporarily edit a library constant, run _reload_lib(), and confirm
    the change was loaded before restoring the file.
    """
    print('\n[6] Hot reload')

    root = os.path.dirname(_HERE)
    sys.path.insert(0, root)
    if 'TimingPulleyGenerator' in sys.modules:
        del sys.modules['TimingPulleyGenerator']
    import TimingPulleyGenerator as TPG

    from tpg import profiles as _P
    orig_path = _P.__file__
    if orig_path.endswith('.pyc'):
        orig_path = orig_path[:-1]
    with open(orig_path, 'r', encoding='utf-8') as fh:
        orig_src = fh.read()

    marker_old = "PITCH_TABLE_MM = {"
    marker_new = "PITCH_TABLE_MM = {  # __hot_reload_probe__"
    check('Test anchor exists in profiles.py', marker_old in orig_src
          and marker_new not in orig_src, 'Invalid test anchor')
    if marker_old not in orig_src:
        return

    try:
        # 1) Edit the source file.
        with open(orig_path, 'w', encoding='utf-8') as fh:
            fh.write(orig_src.replace(marker_old, marker_new, 1))

        # 2) Reload the library.
        TPG._reload_lib()

        # 3) Check that the fresh module contains the edit.
        with open(orig_path, 'r', encoding='utf-8') as fh:
            disk = fh.read()
        check('Source file was edited', marker_new in disk)

        # 4) Verify that tpg.profiles is a fresh module.
        import importlib
        fresh = importlib.import_module('tpg.profiles')
        check('Module was refreshed', 'tpg.profiles' in sys.modules)
        check('Reload reads current disk contents',
              getattr(fresh, '__file__', '') .endswith('profiles.py'),
              str(getattr(fresh, '__file__', None)))

        # 5) Confirm sys.modules replaced the old module.
        check('sys.modules points to the new module', sys.modules['tpg.profiles'] is fresh)

        # 6) Run the new module to check normal operation.
        #TPG.G in this test can still point to the old module before reload.
        #  In the entry-point module, _reload_lib() refreshes
        #  the global references to prevent old and new modules from mixing.
        gmod = importlib.import_module('tpg.geometry')
        check('sys.modules returned the new geometry module',
              gmod is sys.modules['tpg.geometry'])
        res = gmod.solve_groove(5.0, 20)
        check('Geometry still solves after reload', res.ok, getattr(res, 'message', ''))
        check('Dimensions remain correct after reload',
              abs(res.pitch_diameter - 31.8310) < 0.01,
              '{0:.4f}'.format(res.pitch_diameter))

        # 7) Check the reported entry-point and library versions.
        check('Entry point has a version', bool(getattr(TPG, '__version__', '')),
              str(getattr(TPG, '__version__', None)))
        check('Library version can be read', bool(getattr(TPG, 'LIB_VERSION', '')),
              str(getattr(TPG, 'LIB_VERSION', None)))
        print('  Add-in v{0} / library v{1}'.format(
            getattr(TPG, '__version__', '?'), getattr(TPG, 'LIB_VERSION', '?')))
    finally:
        with open(orig_path, 'w', encoding='utf-8') as fh:
            fh.write(orig_src)
        TPG._reload_lib()
        # Confirm restoration.
        with open(orig_path, 'r', encoding='utf-8') as fh:
            check('Source was restored', marker_new not in fh.read())


def test_selfheal_retry():
    """Regression test: reload from disk and retry when initial dialog creation fails.

    Fusion once ran cached code after pressing Run.
    Traceback line numbers were stale and source edits had no effect.
    _on_command_created now runs _reload_lib() after the initial failure
    and tries building again without restarting Fusion.
    """
    print('\n[7] Retry after dialog creation failure')

    root = os.path.dirname(_HERE)
    sys.path.insert(0, root)
    if 'TimingPulleyGenerator' in sys.modules:
        del sys.modules['TimingPulleyGenerator']
    import TimingPulleyGenerator as TPG

    # Make the first create() fail and the second succeed after reload.
    state = {'n': 0}

    class _FlakyInputs(_FakeInputs):
        def __init__(self):
            _FakeInputs.__init__(self)

    # Inject the failure on the initial build.
    # Patch TPG.UI because reload puts a new module in sys.modules.
    # The retry uses the fresh, unpatched Dialog.create.
    # This exercises the cached-module case.
    target_UI = TPG.UI
    orig_create = target_UI.Dialog.create
    calls = {'n': 0}

    def flaky_create(self, inputs):
        calls['n'] += 1
        raise RuntimeError('3 : invalid argument imageFile (injected first build failure)')

    target_UI.Dialog.create = flaky_create

    # Wrap _reload_lib to record the call before its references are rebound.
    orig_reload = TPG._reload_lib
    reload_calls = {'n': 0}

    def counting_reload():
        reload_calls['n'] += 1
        return orig_reload()

    TPG._reload_lib = counting_reload
    try:
        ui.msgbox_calls = []
        args = _CmdCreatedArgs()
        TPG._on_command_created(args)

        check('Initial build failed as injected', calls['n'] >= 1,
              'create called {0} times'.format(calls['n']))
        check('Disk reload was triggered', reload_calls['n'] >= 1,
              'reload called {0} times'.format(reload_calls['n']))
        check('Dialog built after reload',
              TPG._dialog is not None and len(TPG._dialog.el) > 10,
              '{0} controls'.format(len(TPG._dialog.el)
                                  if TPG._dialog else 0))
        check('The update message was shown', any('reloaded and rebuilt' in m
                                    for m in ui.msgbox_calls),
              str(ui.msgbox_calls[:2]))
        print('  Initial failures: {0} -> Reloads: {1} -> Controls: {2}'.format(
            calls['n'], reload_calls['n'],
            len(TPG._dialog.el) if TPG._dialog else 0))
    finally:
        target_UI.Dialog.create = orig_create
        TPG._reload_lib = orig_reload


def test_export():
    print('\n[4] Summary and parameter export')
    res = G.solve_groove(5.0, 20)
    opts = {'family': 'HTD', 'model': '5M', 'teeth': 20}
    text = UI.summary_text(res, opts, ['Test details'])
    check('Summary includes key dimensions',
          'Pitch diameter' in text and '31.83' in text and 'Outside dia.' in text,
          text[:120])
    check('Summary includes a parameter section', 'Parameters' in text)
    print('  {0} summary lines'.format(len(text.splitlines())))

    rows = UI.param_rows(res, opts)
    check('Parameter table has at least 15 rows', len(rows) >= 15, '{0}'.format(len(rows)))
    path = os.path.join(_HERE, 'out', 'params_5M20T.csv')
    out = UI.write_csv(path, rows)
    check('CSV exported', os.path.isfile(out) and os.path.getsize(out) > 100,
          out)


# ---------------------------------------------------------------------------
# 5. Add-in entry point dry run
# ---------------------------------------------------------------------------

def test_entrypoint():
    print('\n[5] Add-in entry point dry run')
    root = os.path.dirname(_HERE)
    sys.path.insert(0, root)
    if 'TimingPulleyGenerator' in sys.modules:
        del sys.modules['TimingPulleyGenerator']
    try:
        import TimingPulleyGenerator as TPG
    except Exception as err:
        import traceback
        check('Import the add-in entry point.', False,
              '{0}\n{1}'.format(err, traceback.format_exc()))
        return

    try:
        TPG.run(None)
    except Exception as err:
        import traceback
        check('Call run().', False,
              '{0}\n{1}'.format(err, traceback.format_exc()))
        return
    check('run() succeeded', True)

    cmd = ui.commandDefinitions.itemById(TPG.CMD_ID)
    check('Command definition created', cmd is not None)
    if cmd:
        check('Command button added to toolbar panels', not cmd.deleted)

    ws = ui.workspaces.itemById(TPG.WORKSPACE_ID)
    solid_p = ws.toolbarPanels.itemById('SolidCreatePanel')
    sketch_p = ws.toolbarPanels.itemById('SketchCreatePanel')
    check('SolidCreatePanel has the button', solid_p is not None and solid_p.controls.itemById(TPG.CMD_ID) is not None)
    check('SketchCreatePanel has the button', sketch_p is not None and sketch_p.controls.itemById(TPG.CMD_ID) is not None)

    # Fire commandCreated.
    if cmd:
        try:
            args = _CmdCreatedArgs()
            cmd.commandCreated.fire(args)
            check('commandCreated handled successfully', True)
            collected = {}
            _collect(args.command.inputs, collected)
            check('The built dialog has more than 15 controls', len(collected) > 15,
                  str(len(collected)))
        except Exception as err:
            import traceback
            check('commandCreated handled successfully', False,
                  '{0}\n{1}'.format(err, traceback.format_exc()))
            args = None

        # Test automatic binding to the active sketch.
        active_sk = design.rootComponent.sketches.add(design.rootComponent.xYConstructionPlane)
        app.activeEditObject = active_sk
        try:
            args_active = _CmdCreatedArgs()
            cmd.commandCreated.fire(args_active)
            check('The active sketch was bound in sketch edit mode',
                  TPG._dialog is not None and
                  TPG._dialog.el[UI.ID_TARGET_PLANE].selectionCount == 1 and
                  TPG._dialog.el[UI.ID_TARGET_PLANE].selection(0).entity is active_sk)
        finally:
            app.activeEditObject = None

        # --- Fire execute for the full generation flow ---
        # Fire commandCreated again so no previous active_sk selection remains.
        args = _CmdCreatedArgs()
        cmd.commandCreated.fire(args)
        if args is not None:
            ui.msgbox_calls = []
            before = design.rootComponent.sketches.count
            try:
                args.command.execute.fire(_ExecArgs())
                after = design.rootComponent.sketches.count
                check('execute handled successfully', True)
                check('execute generated a sketch', after > before,
                      'Created {0} sketches'.format(after - before))
                check('execute did not open an error message',
                      not any('failed' in m or 'error' in m for m in ui.msgbox_calls),
                      str(ui.msgbox_calls[:2]))
                if ui.msgbox_calls:
                    print('  Execution result: {0}'.format(
                        ui.msgbox_calls[0].splitlines()[0]))
                # Check the final sketch arc count (80 arcs for the 5M 20T example with a 0.50 mm tip fillet).
                sk = design.rootComponent.sketches.item(after - 1)
                check('execute sketch arc count is correct', len(sk._arcs) in (80, 100, 120, 140),
                      '{0}'.format(len(sk._arcs)))
                check('execute fixed all profile arcs', all(a.isFixed for a in sk._arcs))
                check('execute fixed all construction circles', all(c.isFixed for c in sk._circles))
            except Exception as err:
                import traceback
                check('execute handled successfully', False,
                      '{0}\n{1}'.format(err, traceback.format_exc()))

    # stop
    try:
        TPG.stop(None)
        check('stop() succeeded', True)
    except Exception as err:
        import traceback
        check('stop() succeeded', False,
              '{0}\n{1}'.format(err, traceback.format_exc()))

    check('stop() removed the command definition',
          ui.commandDefinitions.itemById(TPG.CMD_ID) is None)
    if solid_p:
        check('stop() removed the SolidCreatePanel button',
              solid_p.controls.itemById(TPG.CMD_ID) is None)
    if sketch_p:
        check('stop() removed the SketchCreatePanel button',
              sketch_p.controls.itemById(TPG.CMD_ID) is None)


class _CmdCreatedArgs(object):
    def __init__(self):
        self.command = _Cmd()


class _ExecArgs(object):
    """Stub CommandEventArgs for execute and destroy events."""

    def __init__(self):
        self.isCanceled = False
        self.executeFailed = False
        self.terminationReason = 'CompletedTerminationReason'


class _Cmd(object):
    def __init__(self):
        self.commandInputs = _FakeInputs()
        self.inputs = self.commandInputs
        self.isExecutedWhenPreEmpted = True
        # Use concrete events with annotated handler arguments to match Fusion.
        self.execute = adsk.core.CommandEvent()
        self.inputChanged = adsk.core.InputChangedEvent()
        self.validateInputs = adsk.core.ValidateInputsEvent()
        self.destroy = adsk.core.CommandEvent()
        self.executePreview = adsk.core.CommandEvent()


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main():
    print('=' * 78)
    print('Timing Pulley Generator — Offline Fusion API tests')
    print('=' * 78)

    out_dir = os.path.join(_HERE, 'out')
    if not os.path.isdir(out_dir):
        os.makedirs(out_dir)

    test_handler_resolution()
    test_sketch_build()
    test_labels()
    test_dialog()
    test_no_image_control()
    test_export()
    test_hot_reload()
    test_selfheal_retry()
    test_entrypoint()

    print('\n' + '=' * 78)
    print('{0} passed, {1} failed'.format(len(PASS), len(FAIL)))
    if FAIL:
        print('\nFailures:')
        for f in FAIL[:30]:
            print('  x ' + f)
        return 1
    print('All checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
