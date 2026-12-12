# -*- coding: utf-8 -*-
"""
Timing Pulley Generator — Fusion add-in entry point
====================================

Layout
----

    TimingPulleyGenerator.py       Fusion lifecycle, command coordination, and hot reload
    TimingPulleyGenerator.manifest Add-in manifest
    lib/tpg/profiles.py            Profile data by belt family
    lib/tpg/geometry.py            Pure Python geometry solver with offline checks
    lib/tpg/sketch.py              Fusion sketch generation
    lib/tpg/ui.py                  Command dialog and parameters
    tests/test_geometry.py         Geometry checks outside Fusion
    tests/test_dryrun.py           UI, sketch, and entry-point tests with Fusion API stubs
    tools/make_icons.py            Command icon generator

The command displays a numeric preview.

Installation
----

Copy the complete TimingPulleyGenerator folder to the Fusion add-ins directory:

    %APPDATA%\\Autodesk\\Autodesk Fusion 360\\API\\AddIns\\

In Fusion, open Utilities → Scripts and Add-Ins → Add-Ins, then select and run this add-in.

During development, stop and run the add-in after editing its code.
_reload_lib() reloads the library from disk without restarting Fusion.

Supported profiles
------------

GT 2GT / 3GT / 5GT: theoretical conjugate grooves from manufacturer dimensions and the patent method, with zero machining clearance.
HTD: nominal reference dimensions for 2M / 3M / 5M / 8M / 14M / 20M and custom pitches.
Full ISO profile conformity remains unverified. RPP / T / AT / MXL are pending.
"""

import importlib
import os
import sys
import traceback
import time

import adsk.core
import adsk.fusion

# Bump the add-in version after code changes so the startup log can confirm Fusion
# loaded the expected version.
__version__ = '0.8.0'

# ---------------------------------------------------------------------------
# Hot reload: load all add-in modules from disk at startup.
# ---------------------------------------------------------------------------
#
# Fusion keeps imported Python modules in memory after stopping the add-in.
# Running again can reuse older modules and mix them with updated files,
# causing traceback line numbers to differ from the current source.
# This can obscure the original problem during debugging.
#
# Remove the add-in modules and invalidate the import cache before loading them again.
# This lets Stop and Run pick up changes without restarting Fusion.
#
_PKG = 'tpg'          # Library packages under lib.
_MODULE_PREFIX = _PKG + '.'


def _purge_modules():
    """Remove the add-in modules from sys.modules and invalidate import finder caches."""
    try:
        for name in [n for n in list(sys.modules)
                     if n == _PKG or n.startswith(_MODULE_PREFIX)]:
            sys.modules.pop(name, None)
    except Exception:
        pass
    try:
        # Clear the finder caches for directory contents and compiled bytecode
        # so file additions and removals are seen immediately.
        importlib.invalidate_caches()
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Add lib to sys.path so import tpg can find the package.
# ---------------------------------------------------------------------------

_ADDIN_DIR = os.path.dirname(os.path.abspath(__file__))
_LIB_DIR = os.path.join(_ADDIN_DIR, 'lib')
if _LIB_DIR not in sys.path:
    sys.path.insert(0, _LIB_DIR)

# Clear the cache before importing the on-disk modules.
_purge_modules()

from tpg import geometry as G          # noqa: E402
from tpg import profiles as P          # noqa: E402
from tpg import sketch as SK           # noqa: E402
from tpg import ui as UI               # noqa: E402
from tpg import __version__ as LIB_VERSION   # noqa: E402


def _reload_lib():
    """Reload the library modules and rebind this module's global references.

    Call at the start of run() so Stop and Run picks up the current files.
    This avoids stale modules without a Fusion restart.
    """
    global G, P, SK, UI, LIB_VERSION
    try:
        _purge_modules()
        G = importlib.import_module('tpg.geometry')
        P = importlib.import_module('tpg.profiles')
        SK = importlib.import_module('tpg.sketch')
        UI = importlib.import_module('tpg.ui')
        LIB_VERSION = importlib.import_module('tpg').__version__
    except Exception:
        _log('Library reload failed. Keeping the loaded version:\n{0}'
             .format(traceback.format_exc()))


# ---------------------------------------------------------------------------
# Entry point reload
# ---------------------------------------------------------------------------
#
# The setup above runs when Fusion executes this file.
# Stop and Run can retain the commandCreated callback registered
# during the first load and keep running old code after an edit.
# Traceback line numbers can then disagree with the source.
#
# At the end of the file, compare the registered module and the file on disk.
# Re-execute the entry point if the versions differ so the current file
# is used even when Fusion reuses an older module object.
# ---------------------------------------------------------------------------

def _loaded_version_in_memory():
    """Return the loaded entry-point version, or None if unavailable."""
    try:
        mod = sys.modules.get(__name__)
        if mod is None:
            return None
        return getattr(mod, '__version__', None)
    except Exception:
        return None


def _rerun_self():
    """Re-execute this file in a fresh module and register it in sys.modules.

    This avoids mixing old and new modules. Unreferenced old objects can be collected.
    Log reload failures and continue loading the add-in.
    """
    try:
        import types
        src = open(os.path.abspath(__file__), 'r', encoding='utf-8').read()
        fresh = types.ModuleType(__name__)
        fresh.__file__ = os.path.abspath(__file__)
        fresh.__package__ = ''
        fresh.__builtins__ = __builtins__
        sys.modules[__name__] = fresh          # Register before executing so internal imports can resolve the module.
        code = compile(src, os.path.abspath(__file__), 'exec')
        exec(code, fresh.__dict__)
        _log('Updated entry point detected. Reloaded from disk: '
             '(v{0} -> v{1})'.format(_loaded_version_in_memory(),
                                     getattr(fresh, '__version__', '?')))
    except Exception:
        _log('Entry point reload failed. Keeping the current code:\n{0}'
             .format(traceback.format_exc()))

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CMD_ID = 'TimingPulleyGenerator_Create'
CMD_NAME = 'Timing Pulley'
CMD_TOOLTIP = 'Generate timing pulley sketches with theoretical 2GT, 3GT, and 5GT profiles or HTD reference dimensions.'

PANEL_IDS = ['SolidCreatePanel', 'SketchCreatePanel']
WORKSPACE_ID = 'FusionSolidEnvironment'

_app = adsk.core.Application.get()
_ui = _app.userInterface

_handlers = []
_dialog = None          # type: UI.Dialog


# ---------------------------------------------------------------------------
# Add-in lifecycle
# ---------------------------------------------------------------------------

def run(context):
    """Start the add-in."""
    try:
        # Reload the library so Stop and Run uses the current source.
        # The first reload runs at module level. This pass also rebinds
        #   handler globals such as G, UI, and SK to the refreshed modules.
        _reload_lib()

        _log('{0} started (add-in v{1} / library v{2})'.format(
            CMD_NAME, __version__, LIB_VERSION))
        _log('Module path: {0}'.format(_LIB_DIR))

        # Clear handler references left over from a previous run.
        del _handlers[:]

        # Remove any stale command definition.
        cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()

        icon_folder = os.path.join(_ADDIN_DIR, 'resources', 'command')
        cmd_def = _ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, CMD_TOOLTIP, icon_folder)

        _handlers.append(_make_handler(cmd_def.commandCreated, _on_command_created))

        ws = _ui.workspaces.itemById(WORKSPACE_ID)
        if ws is None:
            _log('Workspace not found: {0}'.format(WORKSPACE_ID))
            return

        for pid in PANEL_IDS:
            panel = ws.toolbarPanels.itemById(pid)
            if panel is None:
                _log('Panel not found: {0}'.format(pid))
                continue
            ctrl = panel.controls.itemById(CMD_ID)
            if not ctrl:
                panel.controls.addCommand(cmd_def)
            _log('Added {0} to {1}'.format(CMD_NAME, pid))
    except Exception:
        _log('Start failed:\n{0}'.format(traceback.format_exc()))
        if _ui:
            _ui.messageBox('Timing Pulley Generator failed to load:\n{0}'
                           .format(traceback.format_exc()))


def stop(context):
    """Stop the add-in and remove toolbar buttons and the command definition."""
    try:
        _log('{0} stopped'.format(CMD_NAME))

        ws = _ui.workspaces.itemById(WORKSPACE_ID)
        if ws:
            for pid in PANEL_IDS:
                panel = ws.toolbarPanels.itemById(pid)
                if panel:
                    ctrl = panel.controls.itemById(CMD_ID)
                    if ctrl:
                        ctrl.deleteMe()

        cmd_def = _ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()
    except Exception:
        _log('Stop failed:\n{0}'.format(traceback.format_exc()))
    finally:
        del _handlers[:]
        globals()['_dialog'] = None


def _log(msg):
    try:
        print('[Timing Pulley] {0}'.format(msg))
    except Exception:
        pass


def _resolve_handler_type(event):
    """Find the handler base class for a Fusion event.

    Handler classes differ by Fusion release. Some releases lack
    adsk.core.EventHandler, so probe them at runtime:

    1. Use the event.add annotation, as in the official
       fusionAddInUtils.event_utils.add_handler example.
    2. Infer it from the event class name (CommandCreatedEvent -> CommandCreatedEventHandler).
    3. Fall back to adsk.core.EventHandler.

    Return the base class or None if the caller must skip event registration.
    """
    # --- 1. Inspect the annotation ---
    try:
        ann = getattr(event.add, '__annotations__', None)
        if ann:
            name = ann.get('handler')
            if isinstance(name, str):
                cls = getattr(adsk.core, name, None)
                if cls is not None:
                    return cls
            elif name is not None:
                return name
    except Exception:
        pass

    # --- 2. Infer from the event class ---
    try:
        ev_name = type(event).__name__          # Example: CommandCreatedEvent
        if ev_name.endswith('Event'):
            cand = ev_name[:-len('Event')] + 'EventHandler'
            cls = getattr(adsk.core, cand, None)
            if cls is not None:
                return cls
    except Exception:
        pass

    # --- 3. Generic base class ---
    return getattr(adsk.core, 'EventHandler', None)


def _make_handler(event, func, name=None):
    """Create and retain an event handler.

    Keep a reference so Python does not collect the handler while it is registered.
    Return the handler or None if no base class is available.
    """
    base = _resolve_handler_type(event)
    if base is None:
        _log('Could not identify the handler base class for {0}. Event skipped.'
             .format(type(event).__name__))
        return None

    label = name or type(event).__name__

    class _H(base):
        def __init__(self):
            try:
                super().__init__()
            except Exception:
                pass

        def notify(self, args):
            try:
                func(args)
            except Exception:
                tb = traceback.format_exc()
                _log('Event handler failed ({0}):\n{1}'.format(label, tb))
                try:
                    _ui.messageBox('Timing Pulley Generator error:\n{0}'.format(tb))
                except Exception:
                    pass

    handler = _H()
    try:
        event.add(handler)
    except Exception:
        _log('Could not register event {0}:\n{1}'.format(label, traceback.format_exc()))
        return None
    return handler


# ---------------------------------------------------------------------------
# Command
# ---------------------------------------------------------------------------

def _on_command_created(args):
    """Build the dialog when the button is clicked."""
    global _dialog

    cmd = args.command
    cmd.isExecutedWhenPreEmpted = False
    inputs = cmd.commandInputs

    design = adsk.fusion.Design.cast(_app.activeProduct)
    if design is None:
        _ui.messageBox('Open a Fusion design document first.')
        return

    _handlers.append(_make_handler(cmd.execute, _on_execute))
    _handlers.append(_make_handler(cmd.inputChanged, _on_input_changed))
    _handlers.append(_make_handler(cmd.validateInputs, _on_validate))
    _handlers.append(_make_handler(cmd.destroy, _on_destroy))

    if _try_create_dialog(design, inputs):
        return

    # Fusion may have reused a cached module. Reload the code from disk and try once more.
    _log('Could not build the dialog. Reloading files from disk and retrying.')
    try:
        _reload_lib()
        _refresh_ui_refs()
        if _try_create_dialog(design, inputs):
            _log('Dialog built after reload')
            _ui.messageBox(
                'An update was detected. The add-in reloaded and rebuilt the dialog.\n\n'
                'Current version: add-in v{0} / library v{1}'.format(__version__,
                                                      LIB_VERSION))
            return
    except Exception:
        _log('Dialog build still failed after reload:\n{0}'.format(traceback.format_exc()))

    _log('Could not build the dialog after reloading.')
    err_detail = _last_create_error if _last_create_error else 'See View → Text Commands for the detailed log.'
    _ui.messageBox('Could not build the settings dialog:\n\n{0}\n\nCurrent version: add-in v{1} / library v{2}'.format(
        err_detail, __version__, LIB_VERSION))


def _save_error_log(tb_str):
    try:
        p = os.path.join(_ADDIN_DIR, 'last_error.log')
        with open(p, 'w', encoding='utf-8') as fh:
            fh.write(tb_str)
    except Exception:
        pass


_last_create_error = ''


def _bind_active_sketch(dialog):
    """Bind target_plane to the active sketch when app.activeEditObject is a Sketch."""
    try:
        active_obj = getattr(_app, 'activeEditObject', None)
        if active_obj is not None and (
            isinstance(active_obj, adsk.fusion.Sketch) or
            hasattr(active_obj, 'sketchCurves') or
            getattr(active_obj, 'objectType', '').endswith('Sketch')
        ):
            sel_plane = dialog.el.get(UI.ID_TARGET_PLANE)
            if sel_plane is not None and hasattr(sel_plane, 'addSelection'):
                try:
                    sel_plane.addSelection(active_obj)
                    _log('Selected the active sketch automatically: {0}'.format(getattr(active_obj, 'name', 'Sketch')))
                except Exception:
                    pass
    except Exception:
        pass


def _try_create_dialog(design, inputs):
    """Try building the dialog with the loaded UI module. Return True on success."""
    global _dialog, _last_create_error
    try:
        _dialog = UI.Dialog(design)
        _dialog.create(inputs)
        _bind_active_sketch(_dialog)
        _log('Dialog built (add-in v{0} / library v{1})'.format(
            __version__, LIB_VERSION))
        return True
    except Exception:
        _last_create_error = traceback.format_exc()
        _log('Dialog build failed:\n{0}'.format(_last_create_error))
        _save_error_log(_last_create_error)
        return False


def _refresh_ui_refs():
    """After the library reload, rebind this module's UI reference."""
    global UI
    UI = importlib.import_module('tpg.ui')


def _on_input_changed(args):
    if _dialog is None:
        return
    try:
        _dialog.update()
    except Exception:
        _log('Dialog refresh failed:\n{0}'.format(traceback.format_exc()))


def _on_validate(args):
    if _dialog is None:
        args.areInputsValid = False
        return
    try:
        ok, msg = _dialog.validate()
        if not ok:
            args.areInputsValid = False
            try:
                _dialog.el[UI.ID_WARN].text = 'Could not generate the pulley:\n{0}'.format(msg)
            except Exception:
                pass
        else:
            args.areInputsValid = True
            try:
                _dialog.el[UI.ID_WARN].text = ''
            except Exception:
                pass
    except Exception:
        args.areInputsValid = False
        _log('Validation failed:\n{0}'.format(traceback.format_exc()))


def _on_destroy(args):
    global _dialog
    del _handlers[1:]        # Keep only the command definition handler registered in run() at index 0.
    _dialog = None


def _on_execute(args):
    """Generate the sketch."""
    if _dialog is None:
        return

    design = adsk.fusion.Design.cast(_app.activeProduct)
    if design is None:
        _ui.messageBox('The current document is not a Fusion design document.')
        return

    execute_started = time.perf_counter()
    try:
        opts = _dialog.read()

        # Use the active sketch when the dialog has no placement plane selected.
        if opts.get('target_plane') is None:
            active_obj = getattr(_app, 'activeEditObject', None)
            if active_obj is not None and (
                isinstance(active_obj, adsk.fusion.Sketch) or
                hasattr(active_obj, 'sketchCurves') or
                getattr(active_obj, 'objectType', '').endswith('Sketch')
            ):
                opts['target_plane'] = active_obj

        res, err = _dialog.solve(opts)
        if res is None:
            _ui.messageBox('Could not generate the pulley:\n{0}'.format(err))
            return

        component = _resolve_component(design)

        build_opts = {
            'sketch_name': opts['sketch_name'],
            'replace': opts['replace'],
            'target_plane': opts.get('target_plane'),
            'center_point': opts.get('center_point'),
            'draw_pitch_circle': opts['draw_pitch_circle'],
            'draw_root_circle': opts['draw_root_circle'],
            'draw_outer_circle': opts['draw_outer_circle'],
            'draw_mouth_line': opts.get('draw_mouth_line', False),
            'draw_center_line': opts.get('draw_center_line', False),
            'labels': opts['labels'],
            'sampled_fallback': opts['sampled_fallback'],
            'compact_gt': opts.get('compact_gt', True),
        }

        out = SK.build(component, res, build_opts)

        # Optional text labels.
        if opts['labels']:
            try:
                cx, cy = out['center']
                SK.draw_labels(out['sketch'], SK.label_items(res, build_opts),
                               cx=cx, cy=cy)
            except Exception:
                pass

        # Record the parameters in design attributes for later reference.
        try:
            _save_attributes(design, res, opts, out['messages'])
        except Exception:
            pass

        # Fit the view.
        try:
            _app.activeViewport.fit()
        except Exception:
            pass

        elapsed = time.perf_counter() - execute_started
        out.setdefault('timings', {})['command_seconds'] = elapsed
        msgs = list(out['messages'])
        if not out['ok']:
            msgs.append('No valid profile was created. Check the parameters and sketch curves.')
        if msgs:
            _ui.messageBox('Generation completed with warnings:\n\n' + '\n'.join(msgs)
                           + '\n\nGenerated {1} profile curves in {0:.2f} seconds.'
                           .format(elapsed, out['arc_count']))
        else:
            _ui.messageBox(
                'Timing pulley sketch “{0}” generated.\n\n'
                'Pitch ⌀{1:.3f} mm / Outside ⌀{2:.3f} mm / {3} teeth\n'
                '{4} profile curves\nGeneration time: {5:.2f} seconds'.format(
                    out['sketch'].name, res.pitch_diameter,
                    res.outer_diameter, res.teeth, out['arc_count'],
                    elapsed))

        _log('Generation complete: {0} curves, {1} profiles'.format(
            out['arc_count'], out['profile_count']))
        if out.get('timings'):
            _log('Timing (seconds): {0}'.format(out['timings']))

    except Exception:
        tb = traceback.format_exc()
        _log('Execution failed:\n{0}'.format(tb))
        _ui.messageBox('Generation failed:\n{0}'.format(tb))


def _resolve_component(design):
    """Choose the component that receives the sketch.

    Use the root component in Part, Assembly, and Hybrid designs.
    """
    return design.rootComponent


def _save_attributes(design, res, opts, messages):
    """Save generation parameters to design attributes for inspection or reproduction."""
    import json
    attrs = design.attributes
    payload = {
        'version': 1,
        'result': res.as_dict(),
        'options': dict((k, str(v)) for k, v in opts.items()),
    }
    text = json.dumps(payload, ensure_ascii=False, indent=1)
    existing = attrs.itemByName('TimingPulleyGenerator', 'LastRun')
    if existing:
        existing.value = text
    else:
        attrs.add('TimingPulleyGenerator', 'LastRun', text)


# ---------------------------------------------------------------------------
# Entry point reload trigger. Keep this at the end of the file.
# ---------------------------------------------------------------------------
#
# Case A: Fusion re-executed the file and has yet to register it in sys.modules.
#         This execution is already using the current source.
# Case B: Fusion retained a module with a different version in sys.modules.
#         Re-execute the current file so subsequent calls use the on-disk source.
#
_MEM_VER = _loaded_version_in_memory()
if _MEM_VER is not None and _MEM_VER != __version__:
    _rerun_self()
