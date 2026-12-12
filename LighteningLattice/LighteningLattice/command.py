"""Native Fusion command dialog and event lifecycle."""
from dataclasses import asdict, fields
import html
import json
from pathlib import Path
import traceback
import adsk.core
import adsk.fusion
from . import fusion_geometry as fg
from . import settings
from .lib.engine import Config, Cancelled, generate
from .lib.exporters import write_svg, write_dxf, write_report

PATTERNS = [("hex", "Hexagonal Honeycomb"), ("triangle", "Equilateral Triangles"), ("square", "Square Grid"),
            ("diamond", "Diamond Grid"), ("circle", "Staggered Round Holes"), ("slot", "Round-End Slots"),
            ("voronoi", "Organic Voronoi"), ("pocket", "Large Ribbed Pockets")]
GRADIENTS = [("none", "Uniform"), ("x", "Along X: Small to Large"), ("y", "Along Y: Small to Large"),
             ("radial", "Radial: Small Center, Large Edge"), ("attractor", "Smaller Near Attractor")]
OUTPUTS = [("sketch", "Closed Sketch Only"), ("through", "Sketch + Through Cut (Both Directions)"),
           ("blind", "Sketch + Depth Cut")]
LENGTHS = {"pitch", "web", "border", "hole_margin", "avoid_margin", "point_radius", "rib_width",
           "override_width", "offset_x", "offset_y", "fillet", "min_width", "tolerance",
           "attractor_radius", "reinforcement", "reinforcement_distance"}
SELECTION_KEYS = ("avoid", "avoid_curves", "avoid_points", "ribs", "overrides", "seeds", "attractors")
_sessions = []


def log(message):
    try:
        adsk.core.Application.get().log(str(message))
    except Exception:
        pass


class CommandHandler(adsk.core.CommandEventHandler):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def notify(self, args):
        self.callback(args)


class InputHandler(adsk.core.InputChangedEventHandler):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def notify(self, args):
        self.callback(args)


class ValidateHandler(adsk.core.ValidateInputsEventHandler):
    def __init__(self, callback):
        super().__init__()
        self.callback = callback

    def notify(self, args):
        self.callback(args)


class Session:
    def __init__(self, command):
        self.app = adsk.core.Application.get()
        self.ui = self.app.userInterface
        self.design = adsk.fusion.Design.cast(self.app.activeProduct)
        if not self.design:
            raise ValueError("Open a Fusion design document first.")
        if adsk.fusion.Sketch.cast(getattr(self.app, "activeEditObject", None)):
            raise ValueError("Click Finish Sketch before selecting a planar face for the cutouts.")
        self.command = command
        self.inputs = {}
        self.handlers = []
        self.preview_group = None
        self.cache_key = None
        self.cache = None
        self.busy = False
        self.loading = False
        self.snapshot = None
        self.snapshot_face = None
        self.snapshot_sketch = None
        self.loaded_source_tokens = {}
        self.create_dialog(settings.load_settings())
        self.listen(command.inputChanged, InputHandler(self.changed))
        self.listen(command.validateInputs, ValidateHandler(self.validate))
        self.listen(command.executePreview, CommandHandler(self.preview))
        self.listen(command.execute, CommandHandler(self.execute))
        self.listen(command.destroy, CommandHandler(self.destroy))
        command.setDialogInitialSize(480, 740)
        command.setDialogMinimumSize(420, 560)
        command.okButtonText = "Generate"
        _sessions.append(self)

    def listen(self, event, handler):
        event.add(handler)
        self.handlers.append(handler)

    def register(self, item, tooltip=""):
        self.inputs[item.id] = item
        if tooltip:
            item.tooltip = tooltip
        return item

    def text(self, parent, key, text, rows=2):
        return self.register(parent.addTextBoxCommandInput(key, "", text, rows, True))

    def select(self, parent, key, label, filters, required=False, maximum=0, tooltip=""):
        item = self.register(parent.addSelectionInput(key, label, tooltip or label), tooltip)
        for selection_filter in filters:
            item.addSelectionFilter(selection_filter)
        item.setSelectionLimits(1 if required else 0, maximum)
        return item

    def boolean(self, parent, key, label, value, tooltip=""):
        return self.register(parent.addBoolValueInput(key, label, True, "", value), tooltip)

    def button(self, parent, key, label):
        resources = str(Path(__file__).resolve().parent / "resources")
        item = self.register(parent.addBoolValueInput(key, label, False, resources, False))
        item.text = label
        return item

    def value(self, parent, key, label, units, value, tooltip=""):
        expression = f"{value} {units}" if units else str(value)
        return self.register(parent.addValueInput(key, label, units,
                                                  adsk.core.ValueInput.createByString(expression)), tooltip)

    def dropdown(self, parent, key, label, options, selected):
        item = self.register(parent.addDropDownCommandInput(key, label,
                            adsk.core.DropDownStyles.TextListDropDownStyle))
        for value, name in options:
            item.listItems.add(name, value == selected, "")
        return item

    def create_dialog(self, c):
        root = self.command.commandInputs
        basic = root.addTabCommandInput("basic_tab", "Lattice").children
        protect = root.addTabCommandInput("protect_tab", "Keepouts / Reinforcement").children
        advanced = root.addTabCommandInput("advanced_tab", "Grading / Quality").children
        output = root.addTabCommandInput("output_tab", "Output / Reuse").children
        self.text(basic, "intro", "<b>Lightening Lattice</b> &nbsp; Select a planar face → Add keepouts → Adjust the lattice → Generate", 2)
        self.select(basic, "face", "Target Planar Face", ["PlanarFaces"], True, 1,
                    "Select a planar face, including faces in assemblies. Existing holes are protected automatically.")
        self.dropdown(basic, "preset", "Built-in Preset", [(k, k) for k in settings.PRESETS], "General Honeycomb")
        self.dropdown(basic, "pattern", "Lattice Pattern", PATTERNS, c.pattern)
        self.value(basic, "pitch", "Cell Spacing", "mm", c.pitch)
        self.value(basic, "density", "Density Multiplier", "", c.density,
                   "1 keeps the original spacing. 2 gives about twice as many cells per unit area. Actual spacing = cell spacing / √multiplier.")
        self.value(basic, "web", "Minimum Web Thickness", "mm", c.web,
                   "Minimum remaining material between holes. Grading and target open area can only increase it.")
        self.value(basic, "border", "Border Width", "mm", c.border)
        self.value(basic, "hole_margin", "Existing Hole Protection Width", "mm", c.hole_margin)
        self.value(basic, "fillet", "Hole Fillet Radius", "mm", c.fillet,
                   "An inward offset followed by a rounded outward offset forms the fillets. Holes too small for the radius are removed. For CNC, enter the tool radius.")
        self.value(basic, "angle", "Lattice Rotation", "deg", c.angle)
        self.value(basic, "offset_x", "X Offset", "mm", c.offset_x)
        self.value(basic, "offset_y", "Y Offset", "mm", c.offset_y)
        self.boolean(basic, "partial", "Clip Partial Cells at Boundary", c.partial,
                     "When off, only holes entirely inside the available area are kept.")

        self.text(protect, "protect_help", "Keep all inputs coplanar with the target face. Select sketch profiles for closed keepout areas. Add circular edges to Curve Keepouts to protect a band around them.", 3)
        self.select(protect, "avoid", "Keepout Regions", ["PlanarFaces", "Profiles"], tooltip="Select one or more coplanar faces or closed sketch profiles.")
        self.select(protect, "avoid_curves", "Curve Keepouts", ["Edges", "SketchCurves"],
                    tooltip="Protect both sides of lines, circles, or splines by the keepout expansion distance.")
        self.select(protect, "avoid_points", "Point Keepouts", ["Vertices", "SketchPoints"])
        self.value(protect, "avoid_margin", "Keepout Expansion", "mm", c.avoid_margin)
        self.value(protect, "point_radius", "Base Point Protection Radius", "mm", c.point_radius,
                   "Final point protection radius = base radius + keepout expansion.")
        self.select(protect, "ribs", "Reinforcement Paths", ["Edges", "SketchCurves"],
                    tooltip="Keep ribs along the selected paths, including circles, splines, and intersecting paths.")
        self.value(protect, "rib_width", "Reinforcement Rib Thickness", "mm", c.rib_width)
        self.select(protect, "overrides", "Local Thickening Paths", ["Edges", "SketchCurves"])
        self.value(protect, "override_width", "Total Local Web Width", "mm", c.override_width,
                   "Keep half the total width on each side of the curve. Select a perimeter edge to thicken the border locally.")
        self.boolean(protect, "ignore_construction", "Ignore Construction Lines in Ribs", c.ignore_construction)
        self.boolean(protect, "bridge_islands", "Connect Protected Islands to Border", c.bridge_islands,
                     "Connect protected inner rings and keepout regions to the border with short ribs to reduce isolated material after cutting.")

        self.dropdown(advanced, "gradient", "Hole Size Grading", GRADIENTS, c.gradient)
        self.value(advanced, "gradient_strength", "Grading Strength (0–0.95)", "", c.gradient_strength)
        self.select(advanced, "attractors", "Grading Attractor", ["Vertices", "SketchPoints"])
        self.value(advanced, "attractor_radius", "Attractor Influence Radius", "mm", c.attractor_radius)
        self.value(advanced, "reinforcement", "Extra Web Thickness Near Keepouts", "mm", c.reinforcement,
                   "Add web thickness near keepouts, fading with distance. Set to 0 to disable.")
        self.value(advanced, "reinforcement_distance", "Thickness Falloff Distance", "mm", c.reinforcement_distance)
        self.value(advanced, "target_open", "Target Open Area % (0 = Off)", "", c.target_open,
                   "Adjust hole size within the cell spacing and minimum web thickness limits. If the target is unreachable, show the maximum achievable value.")
        self.value(advanced, "min_width", "Minimum Hole Width", "mm", c.min_width)
        self.value(advanced, "min_area", "Minimum Hole Area (mm²)", "", c.min_area)
        self.value(advanced, "tolerance", "Curve Tolerance", "mm", c.tolerance,
                   "Boundary sampling tolerance. The geometry engine reserves an extra margin three times this value. Smaller values increase sketch complexity.")
        self.value(advanced, "aspect", "Slot Aspect Ratio", "", c.aspect)
        self.register(advanced.addIntegerSpinnerCommandInput("seed", "Voronoi Random Seed", 0, 2147483647, 1, c.seed))
        self.register(advanced.addIntegerSpinnerCommandInput("relaxation", "Voronoi Relaxation Iterations", 0, 4, 1, c.relaxation))
        self.select(advanced, "seeds", "Custom Voronoi Sites", ["Vertices", "SketchPoints"],
                    tooltip="Leave blank for seeded random sites, or select at least two distinct points to use as fixed sites.")
        self.register(advanced.addIntegerSpinnerCommandInput("max_cells", "Maximum Cell Count", 100, 10000, 100, c.max_cells))

        self.dropdown(output, "output", "Output Mode", OUTPUTS, "sketch")
        self.value(output, "depth", "Cut Depth", "mm", 3)
        self.boolean(output, "flip", "Reverse Depth Cut Direction", False)
        self.boolean(output, "smooth", "Merge Round Holes and Fillets into Arcs", True,
                     "Merge segments that share a circle within tolerance to reduce sketch entities. When off, output uses line segments.")
        self.register(output.addStringValueInput("name", "Sketch Name", "Lightening Lattice"))
        self.boolean(output, "export_dxf", "Export DXF", False)
        self.boolean(output, "export_svg", "Export SVG", False)
        self.boolean(output, "export_report", "Export Settings and Statistics as JSON", False)
        self.select(output, "recipe", "Load Existing Lattice Sketch", ["Sketches"], maximum=1,
                    tooltip="Select a sketch made by this add-in and load it. Adjust the settings to generate a new version while keeping the previous sketch and downstream features.")
        self.button(output, "load_recipe", "Load Sketch Settings and Source Selections")
        self.button(output, "detach_snapshot", "Clear Loaded Geometry Snapshot")
        self.button(output, "import_preset", "Import JSON Preset")
        self.button(output, "export_preset", "Save JSON Preset")
        self.text(output, "reuse_help", "The sketch stores its settings and a geometry snapshot. Load them to generate a new version. If the source model changes, reselect the face and keepouts to sample it again.", 3)

        self.boolean(root, "auto_preview", "Automatic Wireframe Preview", True,
                     "For complex lattices, disable automatic updates and click Refresh Preview when ready. The preview adds no sketch entities.")
        self.button(root, "refresh", "Refresh Preview / Calculate Open Area")
        self.text(root, "stats", "Select a planar face to begin.", 5)
        self.toggle_inputs()

    def choice(self, key, options):
        return options[self.inputs[key].selectedItem.index][0]

    def read_config(self):
        values = {}
        for f in fields(Config):
            key = f.name
            item = self.inputs[key]
            if key == "pattern":
                value = self.choice(key, PATTERNS)
            elif key == "gradient":
                value = self.choice(key, GRADIENTS)
            else:
                value = item.value
                if key in LENGTHS:
                    value *= 10
                elif key == "angle":
                    value *= 180 / 3.141592653589793
            values[key] = value
        config = Config(**values)
        config.validate()
        return config

    def apply_config(self, config):
        self.loading = True
        try:
            for key, value in asdict(config).items():
                item = self.inputs[key]
                if key in ("pattern", "gradient"):
                    options = PATTERNS if key == "pattern" else GRADIENTS
                    item.listItems.item(next(i for i, p in enumerate(options) if p[0] == value)).isSelected = True
                elif key in LENGTHS:
                    item.expression = f"{value} mm"
                elif key == "angle":
                    item.expression = f"{value} deg"
                elif isinstance(value, (bool, int)):
                    item.value = value
                else:
                    item.expression = str(value)
        finally:
            self.loading = False
        self.invalidate()
        self.toggle_inputs()

    def selections(self):
        return {key: [self.inputs[key].selection(i).entity
                      for i in range(self.inputs[key].selectionCount)] for key in SELECTION_KEYS}

    def status(self, message):
        self.inputs["stats"].formattedText = message

    def clear_preview(self):
        if self.preview_group:
            try:
                if self.preview_group.isValid:
                    self.preview_group.deleteMe()
            except RuntimeError:
                pass
            self.preview_group = None

    def invalidate(self):
        self.cache_key = None
        self.cache = None
        self.clear_preview()

    def toggle_inputs(self):
        pattern = self.choice("pattern", PATTERNS)
        gradient = self.choice("gradient", GRADIENTS)
        for key in ("seed", "relaxation", "seeds"):
            self.inputs[key].isEnabled = pattern == "voronoi"
        self.inputs["aspect"].isEnabled = pattern == "slot"
        self.inputs["pitch"].isEnabled = pattern != "pocket"
        self.inputs["density"].isEnabled = pattern != "pocket"
        self.inputs["attractors"].isEnabled = gradient == "attractor"
        self.inputs["attractor_radius"].isEnabled = gradient == "attractor"
        self.inputs["gradient_strength"].isEnabled = gradient != "none"
        blind = self.choice("output", OUTPUTS) == "blind"
        self.inputs["depth"].isEnabled = blind
        self.inputs["flip"].isEnabled = blind

    def file_dialog(self, save, title, extension, filename=""):
        dialog = self.ui.createFileDialog()
        dialog.title = title
        dialog.filter = f"{extension.upper()} (*.{extension})"
        dialog.initialFilename = filename
        result = dialog.showSave() if save else dialog.showOpen()
        if result != adsk.core.DialogResults.DialogOK:
            return None
        path = Path(dialog.filename)
        if save and path.suffix.lower() != "." + extension:
            path = path.with_suffix("." + extension)
        return str(path)

    def load_recipe(self):
        if not self.inputs["recipe"].selectionCount:
            raise ValueError("Select a sketch created by Lightening Lattice first.")
        sketch = self.inputs["recipe"].selection(0).entity
        data = settings.recipe_from_sketch(sketch)
        config = settings.config_from_dict(data["config"])
        faces = self.design.findEntityByToken(data["face_token"])
        face = next((adsk.fusion.BRepFace.cast(item) for item in faces
                     if adsk.fusion.BRepFace.cast(item)), None)
        if not face:
            raise ValueError("The original target face is missing. Clear the snapshot and reselect the face and keepouts.")
        self.loading = True
        missing = []
        try:
            self.inputs["face"].clearSelection()
            self.inputs["face"].addSelection(face)
            for key in SELECTION_KEYS:
                self.inputs[key].clearSelection()
                for token in data.get("sources", {}).get(key, []):
                    entities = self.design.findEntityByToken(token) if token else []
                    if not entities or not self.inputs[key].addSelection(entities[0]):
                        missing.append(key)
            self.snapshot = settings.scene_from_dict(data["scene_snapshot"])
            self.snapshot_face = face
            self.snapshot_sketch = sketch
            self.loaded_source_tokens = data.get("sources", {})
        finally:
            self.loading = False
        self.apply_config(config)
        self.status("Settings and the <b>geometry snapshot</b> were loaded. Generating will create a new sketch version."
                    "If the source geometry changed, clear the snapshot and reselect it." +
                    (" Some source selections are missing. You can still generate from the saved snapshot." if missing else ""))

    def changed(self, args):
        if self.loading or self.busy:
            return
        key = args.input.id
        try:
            if key == "preset":
                self.apply_config(Config(**settings.PRESETS[self.inputs[key].selectedItem.name]))
                return
            if key == "load_recipe":
                self.load_recipe()
                return
            if key == "detach_snapshot":
                self.snapshot = self.snapshot_face = self.snapshot_sketch = None
                self.status("Geometry snapshot cleared. The current selections will be sampled.")
            elif key == "import_preset":
                path = self.file_dialog(False, "Import Lattice Settings", "json")
                if path:
                    self.apply_config(settings.load_preset(path))
                return
            elif key == "export_preset":
                config = self.read_config()
                path = self.file_dialog(True, "Save Lattice Settings", "json", "lattice-preset.json")
                if path:
                    settings.save_preset(path, config)
                    self.status("Preset saved.")
                return
            elif key == "refresh":
                self.invalidate()
                self.compute_preview(force=True)
                return
            elif key == "auto_preview":
                if not self.inputs[key].value:
                    self.clear_preview()
                    return
            elif key in ("face",) + SELECTION_KEYS:
                if self.snapshot:
                    self.snapshot = self.snapshot_face = self.snapshot_sketch = None
                    self.status("Selection changed. The preview now samples the current geometry.")
            if key in {f.name for f in fields(Config)} or key in ("face",) + SELECTION_KEYS:
                self.invalidate()
            self.toggle_inputs()
        except Exception as exc:
            self.status("<b>Input:</b>" + html.escape(str(exc)))
            log(traceback.format_exc())

    def validate(self, args):
        try:
            self.read_config()
            valid = self.inputs["face"].selectionCount == 1
            if self.choice("gradient", GRADIENTS) == "attractor":
                valid = valid and (bool(self.snapshot and self.snapshot.attractors) or
                                   self.inputs["attractors"].selectionCount > 0)
            if self.choice("output", OUTPUTS) == "blind":
                valid = valid and self.inputs["depth"].value > 0
            args.areInputsValid = valid
        except (ValueError, RuntimeError, AttributeError):
            args.areInputsValid = False

    def calculate(self, cancel=None):
        config = self.read_config()
        if not self.inputs["face"].selectionCount:
            raise ValueError("Select the target planar face.")
        face = self.inputs["face"].selection(0).entity
        # Explicit invalidation handles selection changes; compute also keys on
        # every geometry parameter so preview and final output cannot disagree.
        key = json.dumps(asdict(config), sort_keys=True)
        if self.cache_key == key and self.cache:
            return self.cache
        if self.snapshot:
            frame = fg.Frame.from_face(face)
            scene = self.snapshot
        else:
            frame, scene = fg.read_scene(face, self.selections(), config)
        result = generate(scene, config, cancel)
        self.cache = config, face, frame, scene, result
        self.cache_key = key
        return self.cache

    def show_stats(self, result):
        message = (f"<b>{len(result.holes)} holes</b> &nbsp; Open area <b>{result.open_percent:.1f}%</b><br>"
                   f"Net face area {result.face_area:.1f} mm² &nbsp; Cut area {result.removed_area:.1f} mm²<br>"
                   f"{result.candidates} candidate cells &nbsp; Compute time {result.elapsed:.2f} s")
        if self.snapshot:
            message += "<br>Using the saved geometry snapshot. Resample if the source model changes."
        for warning in result.warnings:
            message += "<br>" + html.escape(warning)
        self.status(message)

    def compute_preview(self, force=False):
        if self.busy or not self.inputs["face"].selectionCount:
            return
        if not force and not self.inputs["auto_preview"].value:
            return
        self.busy = True
        try:
            _, _, frame, _, result = self.calculate()
            self.clear_preview()
            self.preview_group = fg.show_preview(self.design.rootComponent, frame, result)
            self.show_stats(result)
            self.app.activeViewport.refresh()
        except Exception as exc:
            self.clear_preview()
            self.status("<b>Preview:</b>" + html.escape(str(exc)))
            log(traceback.format_exc())
        finally:
            self.busy = False

    def preview(self, args):
        self.compute_preview()
        # Preview graphics are not sketch output; execute must always run.
        args.isValidResult = False

    def execute(self, args):
        progress = None
        try:
            self.clear_preview()
            progress = self.ui.createProgressDialog()
            progress.isCancelButtonShown = True
            progress.show("Lightening Lattice", "Calculating and generating closed profiles… %p%", 0, 100, 0)

            def check_cancel():
                adsk.doEvents()
                if progress.wasCancelled:
                    raise Cancelled("Generation canceled.")

            self.busy = True
            config, face, frame, scene, result = self.calculate(check_cancel)
            progress.progressValue = 20

            def update(index, count):
                progress.progressValue = 20 + int(70*index/max(1, count))
                if index % 10 == 0:
                    check_cancel()

            name = self.inputs["name"].value.strip() or "Lightening Lattice"
            sketch = fg.write_sketch(self.design, face, frame, result, config, name,
                                      self.inputs["smooth"].value, update)
            settings.attach_recipe(sketch, face, config, scene, self.selections())
            mode = self.choice("output", OUTPUTS)
            if mode != "sketch":
                fg.cut_sketch(self.design, sketch, face.body, frame, result, mode,
                              self.inputs["depth"].value*10, self.inputs["flip"].value, face)
            progress.progressValue = 100
            progress.hide()
            progress = None
            try:
                settings.save_settings(config)
            except OSError as exc:
                log(f"Preference save failed: {exc}")
            exports = [("export_dxf", "dxf", write_dxf), ("export_svg", "svg", write_svg),
                       ("export_report", "json", write_report)]
            for key, extension, writer in exports:
                if self.inputs[key].value:
                    path = self.file_dialog(True, f"Export {extension.upper()}", extension,
                                            "lightening-lattice."+extension)
                    if path:
                        try:
                            writer(path, result, config)
                        except OSError as exc:
                            self.ui.messageBox(f"Sketch generated. Export failed: {exc}", "Lightening Lattice")
            if result.warnings:
                self.ui.messageBox("Generation complete.\n\n" + "\n".join(result.warnings), "Lightening Lattice")
        except Exception as exc:
            args.executeFailed = True
            args.executeFailedMessage = str(exc)
            log(traceback.format_exc())
        finally:
            self.busy = False
            if progress:
                progress.hide()

    def destroy(self, args):
        self.clear_preview()
        if self in _sessions:
            _sessions.remove(self)
        self.handlers.clear()


class CreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        try:
            Session(args.command)
        except Exception as exc:
            log(traceback.format_exc())
            adsk.core.Application.get().userInterface.messageBox(str(exc), "Lightening Lattice")


def close_sessions():
    for session in list(_sessions):
        session.clear_preview()
    _sessions.clear()
