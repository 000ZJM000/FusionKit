"""Native Fusion command dialog and event lifecycle."""
from dataclasses import asdict, fields
import html
import json
import math
from pathlib import Path
import time
import traceback
import adsk.core
import adsk.fusion
from . import fusion_geometry as fg
from . import settings
from .lib.engine import Config, Cancelled, generate, make_domain_full, parse_custom_avoids
from .lib.exporters import write_svg, write_dxf, write_report

PATTERN_CATEGORIES = [
    ("auto", "Automatic (Branching, Voronoi, or Pockets)"),
    ("fixed", "Fixed Patterns"),
    ("manual", "Draw Your Own (Custom Beams)"),
]
AUTO_PATTERNS = [
    ("branching", "Biomimetic Branching (T-Junctions)"),
    ("voronoi", "Organic Voronoi"),
    ("pocket", "Large Ribbed Pocket"),
]
FIXED_PATTERNS = [
    ("hex", "Hexagonal Honeycomb"),
    ("isogrid", "Isogrid (Hexagons and Triangles)"),
    ("triangle", "Equilateral Triangles"),
    ("square", "Square Grid"),
    ("diamond", "Diamond Grid"),
    ("circle", "Staggered Round Holes"),
    ("slot", "Round-End Slots"),
    ("chevron", "Chevron"),
    ("cairo", "Cairo Pentagons"),
    ("wave", "Wave"),
    ("radial_web", "Radial Web"),
]
MANUAL_PATTERNS = [
    ("custom", "Custom Beams from Sketch Curves"),
]
PATTERNS = AUTO_PATTERNS + FIXED_PATTERNS + MANUAL_PATTERNS
PATTERN_TO_CATEGORY = (
    {k: "auto" for k, _ in AUTO_PATTERNS}
    | {k: "fixed" for k, _ in FIXED_PATTERNS}
    | {k: "manual" for k, _ in MANUAL_PATTERNS}
)
CORNER_STYLES = [("fillet", "Circular Fillet"), ("chamfer", "Straight Chamfer"),
                 ("none", "Sharp Corners")]
GRADIENTS = [("none", "Uniform"), ("x", "Along X: Small to Large"), ("y", "Along Y: Small to Large"),
             ("radial", "Radial: Small Center, Large Edge"), ("attractor", "Smaller Near Attractor")]
OUTPUTS = [("sketch", "Closed Sketch Only"), ("through", "Sketch + Through Cut (One or Both Directions)"),
           ("blind", "Sketch + Depth Cut")]
CUSTOM_AVOID_SHAPES = [("circle", "Circular Keepout"), ("rect", "Rectangular Keepout")]
LENGTHS = {"pitch", "web", "border", "hole_margin", "avoid_margin", "avoid_curve_margin",
           "point_radius", "rib_width", "override_width", "divider_width", "truss_width",
           "offset_x", "offset_y", "fillet", "min_width", "tolerance",
           "attractor_radius", "reinforcement", "reinforcement_distance"}
SELECTION_KEYS = ("dividers", "avoid", "avoid_curves", "avoid_points",
                  "ribs", "overrides", "seeds", "attractors")
_DOMAIN_KEYS = ("border", "hole_margin", "avoid_margin", "avoid_curve_margin", "point_radius",
                "rib_width", "override_width", "divider_width", "tolerance",
                "optimal_truss", "truss_width",
                "ignore_construction", "protect_holes", "fill_closed_avoid_curves",
                "custom_avoids")
_sessions = []


def log(message):
    try:
        adsk.core.Application.get().log(str(message))
    except Exception:
        pass


def _fmt_num(value):
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text if text and text != "-0" else "0"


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
        self.selection_revision = 0
        self.scene_cache_key = None
        self.scene_cache = None
        self.domain_cache_key = None
        self.domain_cache = None
        self.cache_key = None
        self.cache = None
        self.busy = False
        self.loading = False
        self.snapshot = None
        self.snapshot_face = None
        self.snapshot_sketch = None
        self.loaded_source_tokens = {}
        self.custom_avoids_data = []
        self.create_dialog(settings.load_settings())
        self.listen(command.inputChanged, InputHandler(self.changed))
        self.listen(command.validateInputs, ValidateHandler(self.validate))
        self.listen(command.executePreview, CommandHandler(self.preview))
        self.listen(command.execute, CommandHandler(self.execute))
        self.listen(command.destroy, CommandHandler(self.destroy))
        command.setDialogInitialSize(490, 760)
        command.setDialogMinimumSize(430, 560)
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
        expression = f"{_fmt_num(value)} {units}" if units else _fmt_num(value)
        return self.register(parent.addValueInput(key, label, units,
                                                  adsk.core.ValueInput.createByString(expression)), tooltip)

    def dropdown(self, parent, key, label, options, selected):
        item = self.register(parent.addDropDownCommandInput(key, label,
                            adsk.core.DropDownStyles.TextListDropDownStyle))
        for value, name in options:
            item.listItems.add(name, value == selected, "")
        return item

    def refresh_custom_avoids_ui(self):
        box = self.inputs.get("custom_avoids_list")
        if not box:
            return
        if not self.custom_avoids_data:
            box.formattedText = "<i>Add a custom keepout using the controls above.</i>"
            return
        lines = []
        for idx, item in enumerate(self.custom_avoids_data, 1):
            if item["shape"] == "circle":
                lines.append(f"{idx}. Circle, center ({_fmt_num(item['x'])}, {_fmt_num(item['y'])}) "
                             f"R={_fmt_num(item['w'])} mm, expansion = {_fmt_num(item['margin'])} mm")
            else:
                lines.append(f"{idx}. Rectangle, center ({_fmt_num(item['x'])}, {_fmt_num(item['y'])}) "
                             f"{_fmt_num(item['w'])}×{_fmt_num(item['h'])} mm, expansion = {_fmt_num(item['margin'])} mm")
        box.formattedText = "<br>".join(lines)

    def create_dialog(self, c):
        root = self.command.commandInputs
        basic = root.addTabCommandInput("basic_tab", "Lattice").children
        protect = root.addTabCommandInput("protect_tab", "Keepouts / Reinforcement").children
        advanced = root.addTabCommandInput("advanced_tab", "Grading / Quality").children
        output = root.addTabCommandInput("output_tab", "Output / Reuse").children

        self.text(basic, "intro", "<b>Lightening Lattice</b> &nbsp; Select a planar face → Choose a generation mode → Set keepouts and parameters → Generate", 2)
        self.select(basic, "face", "Target Planar Face", ["PlanarFaces"], True, 1,
                    "Select a planar face, including faces in assemblies. Existing holes are protected automatically.")
        init_cat = PATTERN_TO_CATEGORY.get(c.pattern, "auto")
        init_auto = c.pattern if init_cat == "auto" else "branching"
        init_fixed = c.pattern if init_cat == "fixed" else "hex"
        self.dropdown(basic, "pattern_category", "Generation Mode", PATTERN_CATEGORIES, init_cat)
        self.dropdown(basic, "pattern_auto", "Automatic Pattern", AUTO_PATTERNS, init_auto)
        self.dropdown(basic, "pattern_fixed", "Fixed Pattern", FIXED_PATTERNS, init_fixed)
        self.select(basic, "dividers", "Custom Beams (Sketch Curves or Edges)", ["SketchCurves", "Edges"],
                    tooltip="Select sketch curves or model edges on the face to divide it along custom beams and finish the corners.")
        self.value(basic, "divider_width", "Custom Beam Width", "mm", c.divider_width,
                   "Total width of material retained along each selected beam centerline.")
        self.value(basic, "pitch", "Cell Spacing", "mm", c.pitch)
        self.value(basic, "density", "Density Multiplier", "", c.density,
                   "1 keeps the original spacing. 2 gives about twice as many cells per unit area. Actual spacing = cell spacing / √multiplier.")
        self.value(basic, "web", "Minimum Web Thickness", "mm", c.web,
                   "Minimum remaining material between holes. Grading and target open area can only increase it.")
        self.register(basic.addIntegerSpinnerCommandInput("seed", "Random Seed", 0, 2147483647, 1, c.seed))
        self.value(basic, "border", "Border Width", "mm", c.border)
        self.value(basic, "hole_margin", "Existing Hole Protection Width", "mm", c.hole_margin)
        self.dropdown(basic, "corner_style", "Corner Style", CORNER_STYLES, c.corner_style)
        self.value(basic, "fillet", "Fillet Radius / Chamfer Size", "mm", c.fillet,
                   "Circular fillets use native Fusion SketchArc entities. Straight chamfers create beveled corners. For CNC fillets, enter the tool radius.")
        self.value(basic, "angle", "Lattice Rotation", "deg", c.angle)
        self.value(basic, "offset_x", "X Offset", "mm", c.offset_x)
        self.value(basic, "offset_y", "Y Offset", "mm", c.offset_y)
        self.boolean(basic, "partial", "Clip Partial Cells at Boundary", c.partial,
                     "When off, only holes entirely inside the available area are kept.")

        self.text(protect, "protect_help", "Use inputs coplanar with the target face. Select closed sketch profiles or curves, or enter dimensions and coordinates for custom keepouts below.", 3)
        self.boolean(protect, "protect_holes", "Protect Existing Holes Automatically", c.protect_holes,
                     "Turn off to omit the extra protection ring around existing holes.")
        self.select(protect, "avoid", "Keepout Regions", ["PlanarFaces", "Profiles"], tooltip="Select one or more coplanar faces or closed sketch profiles.")
        self.select(protect, "avoid_curves", "Curve Keepouts", ["Edges", "SketchCurves"],
                    tooltip="Select lines, circles, or splines. Closed curves can protect the entire enclosed region.")
        self.boolean(protect, "fill_closed_avoid_curves", "Fill Closed Curve Keepouts",
                     c.fill_closed_avoid_curves,
                     "When enabled, protect the filled region inside a closed curve and expand it outward. Otherwise, protect a band around its boundary.")
        self.value(protect, "avoid_margin", "Face, Closed Region, and Point Expansion", "mm", c.avoid_margin)
        self.value(protect, "avoid_curve_margin", "Curve Keepout Width per Side", "mm", c.avoid_curve_margin,
                   "Width of the band on each side of an open curve or an unfilled closed curve.")
        self.select(protect, "avoid_points", "Point Keepouts", ["Vertices", "SketchPoints"])
        self.value(protect, "point_radius", "Base Point Protection Radius", "mm", c.point_radius,
                   "Final point protection radius = base radius + keepout expansion.")
        self.select(protect, "ribs", "Reinforcement Paths", ["Edges", "SketchCurves"],
                    tooltip="Keep ribs along the selected paths, including circles, splines, and intersecting paths.")
        self.value(protect, "rib_width", "Reinforcement Rib Thickness", "mm", c.rib_width)
        self.select(protect, "overrides", "Local Thickening Paths", ["Edges", "SketchCurves"])
        self.value(protect, "override_width", "Total Local Web Width", "mm", c.override_width,
                   "Keep half the total width on each side of the curve. Select a perimeter edge to thicken the border locally.")
        self.boolean(protect, "ignore_construction", "Ignore Construction Lines in Ribs and Dividers", c.ignore_construction)
        self.boolean(protect, "bridge_islands", "Connect Protected Islands to Border", c.bridge_islands,
                     "Connect protected inner rings and keepout regions to the border with short ribs to reduce isolated material after cutting.")
        self.boolean(protect, "optimal_truss", "Load-Distributing Truss Connections", c.optimal_truss,
                     "Connect the keepouts and inner-hole protection rings with triangular trusses and distribute anchor ribs around the border.")
        self.value(protect, "truss_width", "Truss Rib Width", "mm", c.truss_width,
                   "Width of the truss ribs. They blend into the protected rings and corner fillets.")

        self.dropdown(protect, "custom_avoid_shape", "Custom Keepout Shape", CUSTOM_AVOID_SHAPES, "circle")
        self.value(protect, "custom_avoid_x", "Center X Offset from Face Center", "mm", 0.0)
        self.value(protect, "custom_avoid_y", "Center Y Offset from Face Center", "mm", 0.0)
        self.value(protect, "custom_avoid_w", "Radius / Rectangle Width", "mm", 10.0)
        self.value(protect, "custom_avoid_h", "Rectangle Height", "mm", 10.0)
        self.value(protect, "custom_avoid_margin", "Custom Keepout Expansion", "mm", 2.0)
        self.button(protect, "add_custom_avoid", "Add Custom Keepout")
        self.button(protect, "undo_custom_avoid", "Remove Last Keepout")
        self.button(protect, "clear_custom_avoids", "Clear Custom Keepouts")
        self.text(protect, "custom_avoids_list", "", 3)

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
        self.register(advanced.addIntegerSpinnerCommandInput("relaxation", "Voronoi Relaxation Iterations", 0, 4, 1, c.relaxation))
        self.select(advanced, "seeds", "Custom Voronoi Sites", ["Vertices", "SketchPoints"],
                    tooltip="Leave blank for seeded random sites, or select at least two distinct points to use as fixed sites.")
        self.register(advanced.addIntegerSpinnerCommandInput("max_cells", "Maximum Cell Count", 100, 10000, 100, c.max_cells))

        self.dropdown(output, "output", "Output Mode", OUTPUTS, "sketch")
        self.value(output, "depth", "Cut Depth", "mm", 3)
        self.boolean(output, "flip", "Reverse Depth Cut Direction", False)
        self.boolean(output, "smooth", "Create Native Arcs and Circles", True,
                     "Use Fusion arc and circle entities in the sketch. When off, output uses line segments.")
        self.boolean(output, "lock_sketch", "Fix Sketch Curves", c.lock_sketch,
                     "Turn this off to speed up sketch solving for many holes. Enable it to prevent accidental dragging.")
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

        self.custom_avoids_data = parse_custom_avoids(c.custom_avoids)
        self.refresh_custom_avoids_ui()
        self.toggle_inputs()

    def choice(self, key, options):
        return options[self.inputs[key].selectedItem.index][0]

    def current_category(self):
        return self.choice("pattern_category", PATTERN_CATEGORIES)

    def current_pattern(self):
        category = self.current_category()
        if category == "auto":
            return self.choice("pattern_auto", AUTO_PATTERNS)
        if category == "fixed":
            return self.choice("pattern_fixed", FIXED_PATTERNS)
        return "custom"

    def select_pattern(self, pattern):
        category = PATTERN_TO_CATEGORY.get(pattern, "auto")
        cat_item = self.inputs["pattern_category"]
        cat_idx = next(i for i, p in enumerate(PATTERN_CATEGORIES) if p[0] == category)
        cat_item.listItems.item(cat_idx).isSelected = True
        if category == "auto":
            idx = next(i for i, p in enumerate(AUTO_PATTERNS) if p[0] == pattern)
            self.inputs["pattern_auto"].listItems.item(idx).isSelected = True
        elif category == "fixed":
            idx = next(i for i, p in enumerate(FIXED_PATTERNS) if p[0] == pattern)
            self.inputs["pattern_fixed"].listItems.item(idx).isSelected = True

    def read_config(self):
        values = {}
        for f in fields(Config):
            key = f.name
            if key == "custom_avoids":
                values[key] = (json.dumps(self.custom_avoids_data, ensure_ascii=False)
                               if self.custom_avoids_data else "")
                continue
            if key == "pattern":
                values[key] = self.current_pattern()
                continue
            item = self.inputs[key]
            if key == "corner_style":
                value = self.choice(key, CORNER_STYLES)
            elif key == "gradient":
                value = self.choice(key, GRADIENTS)
            else:
                value = item.value
                if key in LENGTHS:
                    value = round(value * 10.0, 6)
                elif key == "angle":
                    value = round(value * 180.0 / math.pi, 6)
                elif isinstance(value, float):
                    value = round(value, 6)
            values[key] = value
        config = Config(**values)
        config.validate()
        return config

    def apply_config(self, config):
        self.loading = True
        try:
            for key, value in asdict(config).items():
                if key == "custom_avoids":
                    self.custom_avoids_data = parse_custom_avoids(value)
                    self.refresh_custom_avoids_ui()
                    continue
                if key == "pattern":
                    self.select_pattern(value)
                    continue
                item = self.inputs[key]
                if key in ("corner_style", "gradient"):
                    options = CORNER_STYLES if key == "corner_style" else GRADIENTS
                    item.listItems.item(next(i for i, p in enumerate(options) if p[0] == value)).isSelected = True
                elif key in LENGTHS:
                    item.expression = f"{_fmt_num(value)} mm"
                elif key == "angle":
                    item.expression = f"{_fmt_num(value)} deg"
                elif isinstance(value, (bool, int)):
                    item.value = value
                else:
                    item.expression = _fmt_num(value)
        finally:
            self.loading = False
        self.invalidate()
        self.toggle_inputs()

    def selections(self):
        data = {key: [self.inputs[key].selection(i).entity
                      for i in range(self.inputs[key].selectionCount)] for key in SELECTION_KEYS}
        if self.current_pattern() != "custom":
            data["dividers"] = []
        return data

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

    def invalidate(self, selection_changed=False):
        self.cache_key = None
        self.cache = None
        if selection_changed:
            self.selection_revision += 1
            self.scene_cache_key = None
            self.scene_cache = None
            self.domain_cache_key = None
            self.domain_cache = None
        self.clear_preview()

    def toggle_inputs(self):
        cat = self.current_category()
        pattern = self.current_pattern()
        gradient = self.choice("gradient", GRADIENTS)
        corner_style = self.choice("corner_style", CORNER_STYLES)
        blind = self.choice("output", OUTPUTS) == "blind"

        def _show(key, active):
            item = self.inputs[key]
            item.isVisible = active
            item.isEnabled = active

        _show("pattern_auto", cat == "auto")
        _show("pattern_fixed", cat == "fixed")
        _show("dividers", cat == "manual")
        _show("divider_width", cat == "manual")
        _show("pitch", pattern not in ("pocket", "custom"))
        _show("density", pattern not in ("pocket", "custom"))
        _show("web", pattern != "custom")
        _show("seed", pattern in ("branching", "voronoi"))
        _show("angle", pattern not in ("pocket", "custom", "voronoi"))
        _show("offset_x", pattern not in ("pocket", "custom", "voronoi", "branching"))
        _show("offset_y", pattern not in ("pocket", "custom", "voronoi", "branching"))
        _show("partial", pattern not in ("pocket", "custom", "branching"))
        _show("fillet", corner_style != "none")
        _show("hole_margin", bool(self.inputs["protect_holes"].value))
        _show("truss_width", bool(self.inputs["optimal_truss"].value))
        _show("relaxation", pattern == "voronoi")
        _show("seeds", pattern == "voronoi")
        _show("aspect", pattern == "slot")
        _show("attractors", gradient == "attractor")
        _show("attractor_radius", gradient == "attractor")
        _show("gradient_strength", gradient != "none")
        _show("custom_avoid_h", self.choice("custom_avoid_shape", CUSTOM_AVOID_SHAPES) == "rect")
        _show("depth", blind)
        _show("flip", blind)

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
            snap_data = data.get("scene_snapshot")
            self.snapshot = settings.scene_from_dict(snap_data) if snap_data else None
            self.snapshot_face = face if self.snapshot else None
            self.snapshot_sketch = sketch if self.snapshot else None
            self.loaded_source_tokens = data.get("sources", {})
        finally:
            self.loading = False
        self.invalidate(selection_changed=True)
        self.apply_config(config)
        self.status("Settings and the <b>geometry snapshot</b> were loaded. Generating will create a new sketch version."
                    "If the source geometry changed, clear the snapshot and reselect it." +
                    (" Some source selections are missing. You can still generate from the saved snapshot." if missing else ""))

    def _add_custom_avoid(self):
        shape = self.choice("custom_avoid_shape", CUSTOM_AVOID_SHAPES)
        x = round(self.inputs["custom_avoid_x"].value * 10.0, 4)
        y = round(self.inputs["custom_avoid_y"].value * 10.0, 4)
        w = round(self.inputs["custom_avoid_w"].value * 10.0, 4)
        h = round(self.inputs["custom_avoid_h"].value * 10.0, 4)
        margin = round(self.inputs["custom_avoid_margin"].value * 10.0, 4)
        if w <= 0 or (shape == "rect" and h <= 0):
            raise ValueError("The custom keepout radius, width, and height must be positive.")
        if margin < 0:
            raise ValueError("Custom keepout expansion must be nonnegative.")
        entry = {"shape": shape, "x": x, "y": y, "w": w, "h": h if shape == "rect" else w, "margin": margin}
        self.custom_avoids_data.append(entry)
        self.refresh_custom_avoids_ui()
        self.invalidate()

    def changed(self, args):
        if self.loading or self.busy:
            return
        key = args.input.id
        try:
            if key == "load_recipe":
                self.load_recipe()
                return
            if key == "detach_snapshot":
                self.snapshot = self.snapshot_face = self.snapshot_sketch = None
                self.invalidate(selection_changed=True)
                self.status("Geometry snapshot cleared. The current selections will be sampled.")
                return
            if key == "add_custom_avoid":
                self._add_custom_avoid()
                return
            if key == "undo_custom_avoid":
                if self.custom_avoids_data:
                    self.custom_avoids_data.pop()
                    self.refresh_custom_avoids_ui()
                    self.invalidate()
                return
            if key == "clear_custom_avoids":
                if self.custom_avoids_data:
                    self.custom_avoids_data.clear()
                    self.refresh_custom_avoids_ui()
                    self.invalidate()
                return
            if key == "custom_avoid_shape":
                self.toggle_inputs()
                return
            if key == "import_preset":
                path = self.file_dialog(False, "Import Lattice Settings", "json")
                if path:
                    self.apply_config(settings.load_preset(path))
                return
            if key == "export_preset":
                config = self.read_config()
                path = self.file_dialog(True, "Save Lattice Settings", "json", "lattice-preset.json")
                if path:
                    settings.save_preset(path, config)
                    self.status("Preset saved.")
                return
            if key == "refresh":
                self.invalidate()
                self.compute_preview(force=True)
                return
            if key == "auto_preview":
                if not self.inputs[key].value:
                    self.clear_preview()
                    return
            elif key in ("face",) + SELECTION_KEYS:
                if self.snapshot:
                    self.snapshot = self.snapshot_face = self.snapshot_sketch = None
                    self.status("Selection changed. The preview now samples the current geometry.")
                self.invalidate(selection_changed=True)
                self.toggle_inputs()
                return
            if key in ("pattern_category", "pattern_auto", "pattern_fixed") or key in {f.name for f in fields(Config)}:
                self.invalidate()
            self.toggle_inputs()
        except Exception as exc:
            self.status("<b>Input:</b>" + html.escape(str(exc)))
            log(traceback.format_exc())

    def validate(self, args):
        try:
            config = self.read_config()
            valid = self.inputs["face"].selectionCount == 1
            if config.pattern == "custom":
                has_snap_beams = bool(self.snapshot and (getattr(self.snapshot, "dividers", None)
                                                         or getattr(self.snapshot, "ribs", None)))
                has_sel_beams = self.inputs["dividers"].selectionCount > 0 or self.inputs["ribs"].selectionCount > 0
                valid = valid and (has_snap_beams or has_sel_beams)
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
        cfg_dict = asdict(config)
        key = (self.selection_revision, bool(self.snapshot), json.dumps(cfg_dict, sort_keys=True))
        if self.cache_key == key and self.cache:
            return self.cache

        scene_key = (self.selection_revision, bool(self.snapshot), config.pattern == "custom",
                     config.tolerance, config.ignore_construction)
        if self.scene_cache_key == scene_key and self.scene_cache:
            frame, scene = self.scene_cache
        else:
            if self.snapshot:
                frame = fg.Frame.from_face(face)
                scene = self.snapshot
            else:
                frame, scene = fg.read_scene(face, self.selections(), config)
            self.scene_cache_key = scene_key
            self.scene_cache = (frame, scene)

        domain_key = (scene_key, tuple(cfg_dict[k] for k in _DOMAIN_KEYS))
        if self.domain_cache_key == domain_key and self.domain_cache:
            domain = self.domain_cache
        else:
            domain = make_domain_full(scene, config)
            self.domain_cache_key = domain_key
            self.domain_cache = domain

        result = generate(scene, config, cancel, cached_domain=domain)
        self.cache = config, face, frame, scene, result
        self.cache_key = key
        return self.cache

    def show_stats(self, result):
        message = (f"<b>{len(result.holes)} holes</b> &nbsp; Open area <b>{result.open_percent:.1f}%</b><br>"
                   f"Net face area {result.face_area:.1f} mm² &nbsp; Cut area {result.removed_area:.1f} mm²<br>"
                   f"{result.candidates} candidate cells &nbsp; Compute time {result.elapsed:.2f} s"
                   + (f" &nbsp; Truss groups: {len(result.truss_paths)} " if getattr(result, "truss_paths", None) else ""))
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
            _, face, frame, _, result = self.calculate()
            self.clear_preview()
            owner = fg.target_component(self.design, face)
            self.preview_group = fg.show_preview(owner, frame, result)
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
        stage = "Calculating geometry"
        try:
            self.clear_preview()
            progress = self.ui.createProgressDialog()
            progress.isCancelButtonShown = True
            progress.show("Lightening Lattice", "Calculating and generating closed profiles… %p%", 0, 100, 0)
            last_ui = [time.monotonic()]

            def check_cancel(force_events=False):
                now = time.monotonic()
                if force_events or now - last_ui[0] >= 0.15:
                    last_ui[0] = now
                    adsk.doEvents()
                    if progress.wasCancelled:
                        raise Cancelled("Generation canceled.")

            self.busy = True
            config, face, frame, scene, result = self.calculate(check_cancel)
            progress.progressValue = 20

            def update(index, count):
                now = time.monotonic()
                if now - last_ui[0] >= 0.15 or index + 1 == count:
                    progress.progressValue = 20 + int(70 * index / max(1, count))
                    check_cancel(force_events=True)

            stage = "Creating sketch"
            name = self.inputs["name"].value.strip() or "Lightening Lattice"
            sketch = fg.write_sketch(self.design, face, frame, result, config, name,
                                     self.inputs["smooth"].value, update)
            settings.attach_recipe(sketch, face, config, scene, self.selections())
            mode = self.choice("output", OUTPUTS)
            if mode != "sketch":
                stage = "Extrude cutting"
                fg.cut_sketch(self.design, sketch, face.body, frame, result, mode,
                              self.inputs["depth"].value * 10, self.inputs["flip"].value, face)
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
                                            "lightening-lattice." + extension)
                    if path:
                        try:
                            writer(path, result, config)
                        except OSError as exc:
                            self.ui.messageBox(f"Sketch generated. Export failed: {exc}", "Lightening Lattice")
            if result.warnings:
                self.ui.messageBox("Generation complete.\n\n" + "\n".join(result.warnings), "Lightening Lattice")
        except Exception as exc:
            tb = traceback.format_exc()
            settings.write_error_log(f"[{stage}] {exc}\n\n{tb}")
            args.executeFailed = True
            args.executeFailedMessage = f"[{stage}] {exc}"
            log(tb)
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
            tb = traceback.format_exc()
            settings.write_error_log(tb)
            log(tb)
            adsk.core.Application.get().userInterface.messageBox(str(exc), "Lightening Lattice")


def close_sessions():
    for session in list(_sessions):
        session.clear_preview()
    _sessions.clear()
