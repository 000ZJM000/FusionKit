"""
WormGearGenerator.py - Fusion entry point for the parametric worm gear generator.

The worm uses a helical sweep cut. The wheel uses a loft of conjugate sections and a circular cut pattern.
Based on GB/T 10085-2018.
"""

import sys
import os
import math
import traceback
import importlib

import adsk.core
import adsk.fusion

# Put the absolute add-in path first on sys.path.
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir in sys.path:
    sys.path.remove(current_dir)
sys.path.insert(0, current_dir)


def reload_submodules():
    """Reload submodules so Fusion uses the current workspace files instead of cached modules from an older path."""
    if current_dir in sys.path:
        sys.path.remove(current_dir)
    sys.path.insert(0, current_dir)

    # Invalidate the importlib directory cache. The bytecode cache checks only mtime and size,
    # so rapid file edits can leave a reload using stale bytecode.
    importlib.invalidate_caches()

    for mod in ["doc_intent", "worm_phase", "gear_builder", "worm_builder", "worm_math"]:
        if mod in sys.modules:
            del sys.modules[mod]

    import worm_math
    import worm_builder
    import gear_builder
    import doc_intent
    import worm_phase
    return worm_math, worm_builder, gear_builder, doc_intent, worm_phase


# Initial module imports.
worm_math, worm_builder, gear_builder, doc_intent, worm_phase = reload_submodules()

from worm_math import WormGearMath
from worm_builder import build_worm
from gear_builder import build_worm_wheel

COMMAND_ID = "ParametricWormGearGeneratorCmd"
COMMAND_NAME = "Worm Gear Generator"
COMMAND_DESCRIPTION = "Generate worm and wheel solids or a meshed assembly using GB/T 10085 and lofted conjugate sections."
WORKSPACE_ID = "FusionSolidEnvironment"
PANEL_ID = "SolidCreatePanel"

# Keep global event handlers alive so Fusion UI events continue to fire.
# Each command instance registers its own handlers. Release them when the command closes
# so the handler list does not grow with each use.
handlers = []

# Store the last live validation failure for display in the dialog.
_last_calc_error = ""


class WormGearCommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def __init__(self):
        super().__init__()
        self._batch = []

    def notify(self, args: adsk.core.CommandCreatedEventArgs):
        try:
            cmd = args.command
            # The API property is spelled isExecutedWhenPreEmpted, with an uppercase E.
            # Fusion silently ignored assignments to the misspelled property.
            try:
                cmd.isExecutedWhenPreEmpted = False
            except Exception:
                pass

            # Register lifecycle and input handlers owned by this instance.
            # Release them when the instance is destroyed.
            self._batch = []

            def _reg(event, handler_obj):
                event.add(handler_obj)
                self._batch.append(handler_obj)
                handlers.append(handler_obj)

            _reg(cmd.execute, WormGearCommandExecuteHandler())
            _reg(cmd.inputChanged, WormGearInputChangedHandler())
            _reg(cmd.validateInputs, WormGearValidateInputsHandler())
            _reg(cmd.destroy, WormGearCommandDestroyHandler(self))

            inputs = cmd.commandInputs

            # Dialog introduction.
            intro = inputs.addTextBoxCommandInput(
                "intro_text", "", "", 3, True
            )
            intro.isFullWidth = True
            intro.formattedText = (
                "<b>Parametric Worm Gear Generator</b> uses GB/T 10085-2018 geometry to generate"
                "a cylindrical worm of the specified length and a conjugate wheel solid.<br>"
                "Design Checks update as you edit the inputs. "
                "Generation stops and reports a reason when validation fails."
            )

            # =================================================================
            # Group 1: Generation Setup
            # =================================================================
            grp_target = inputs.addGroupCommandInput("grp_target", "Generation Setup")
            grp_target.isExpanded = True
            gt = grp_target.children

            drop_target = gt.addDropDownCommandInput(
                "target_comp", "Generate", adsk.core.DropDownStyles.TextListDropDownStyle
            )
            drop_target.listItems.add("Assembly (Worm + Wheel with Revolute Joints)", True)
            drop_target.listItems.add("Wheel Only", False)
            drop_target.listItems.add("Worm Only", False)
            drop_target.tooltip = (
                "Assembly places the parts on 90° crossed axes and adds revolute joints and a ratio-based motion link.\n"
                "Wheel Only and Worm Only generate a single solid."
            )

            drop_profile = gt.addDropDownCommandInput(
                "worm_type", "Worm Profile", adsk.core.DropDownStyles.TextListDropDownStyle
            )
            drop_profile.listItems.add("ZA Archimedean (Straight Axial Profile)", True)
            drop_profile.listItems.add("ZN (Straight Normal Profile)", False)
            drop_profile.tooltip = (
                "ZA uses a straight axial profile and a standard axial pressure angle of 20°. It is the usual choice under GB/T 10085.\n"
                "ZN uses a straight normal profile and a standard normal pressure angle of 20°.\n"
                "Both sweep a normal-section cutter along a helix. The sweep is exact for ZN and a normal-section approximation for ZA."
            )

            drop_dir = gt.addDropDownCommandInput(
                "direction", "Helix Hand", adsk.core.DropDownStyles.TextListDropDownStyle
            )
            drop_dir.listItems.add("Right-Hand (Common)", True)
            drop_dir.listItems.add("Left-Hand", False)
            drop_dir.tooltip = (
                "Worm helix hand also sets the wheel tooth-space direction and\n"
                "the motion link direction. Match it to the application."
            )

            drop_quality = gt.addDropDownCommandInput(
                "quality", "Tooth Surface Loft Quality", adsk.core.DropDownStyles.TextListDropDownStyle
            )
            drop_quality.listItems.add("High (9 Sections, Recommended)", True)
            drop_quality.listItems.add("Ultra (11 Sections)", False)
            drop_quality.listItems.add("Standard (7 Sections)", False)
            drop_quality.listItems.add("Fast (5 Sections)", False)
            drop_quality.tooltip = (
                "Loft sections of the conjugate tooth space across the wheel face width.\n"
                "More sections give a smoother surface and take longer to generate.\n"
                "For high tooth counts (z2 near 120), try Fast first."
            )

            # =================================================================
            # Group 2: Basic Parameters (GB/T 10085)
            # =================================================================
            grp_basic = inputs.addGroupCommandInput("grp_basic", "Basic Parameters (GB/T 10085)")
            grp_basic.isExpanded = True
            gb = grp_basic.children

            inp_module = gb.addValueInput(
                "module", "Module m", "mm", adsk.core.ValueInput.createByString("2.0 mm")
            )
            inp_module.tooltip = "Axial module mx = m. Standard series: 1, 1.25, 1.6, 2, 2.5, 3.15, 4, 5, 6.3, 8, 10 mm."

            inp_z1 = gb.addIntegerSpinnerCommandInput("z1", "Worm Starts z1", 1, 6, 1, 1)
            inp_z1.tooltip = (
                "Number of worm starts. Ratio i = z2 / z1.\n"
                "Recommended values are 1, 2, 4, and 6. A single start favors self-locking, while more starts improve efficiency."
            )

            inp_z2 = gb.addIntegerSpinnerCommandInput("z2", "Wheel Teeth z2", 17, 120, 1, 30)
            inp_z2.tooltip = (
                "Use at least 17 wheel teeth to avoid severe undercut.\n"
                "GB/T 10085 recommends 28–80 teeth."
            )

            inp_q = gb.addFloatSpinnerCommandInput("q", "Diameter Factor q", "", 6.0, 25.0, 0.5, 10.0)
            inp_q.tooltip = (
                "q = d1 / m sets worm pitch diameter and lead angle γ = arctan(z1 / q).\n"
                "q must exceed 2.4 to keep the worm root diameter positive.\n"
                "Recommended values: 6.3, 7.1, 8, 9, 10, 11.2, 12.5, 14, 16, 18, 20, 22.4, 25.\n"
                "Larger q increases stiffness and reduces the lead angle."
            )

            inp_alpha = gb.addValueInput(
                "alpha", "Pressure Angle α", "deg", adsk.core.ValueInput.createByString("20.0 deg")
            )
            inp_alpha.tooltip = "The standard value is usually 20°. ZA uses axial pressure angle and ZN uses normal pressure angle."

            # =================================================================
            # Group 3: Center Distance and Profile Shift
            # =================================================================
            grp_dist = inputs.addGroupCommandInput("grp_dist", "Center Distance and Profile Shift")
            grp_dist.isExpanded = True
            gd = grp_dist.children

            drop_mode = gd.addDropDownCommandInput(
                "dist_mode", "Calculation Mode", adsk.core.DropDownStyles.TextListDropDownStyle
            )
            drop_mode.listItems.add("Calculate Center Distance a from Profile Shift x2", True)
            drop_mode.listItems.add("Calculate Profile Shift x2 from Specified Center Distance a", False)
            drop_mode.tooltip = (
                "Choose one calculation mode:\n"
                "· From x2: a = 0.5·m·(q + z2 + 2·x2), useful for selecting a shift during design.\n"
                "· From a: x2 = a/m − 0.5·(q + z2), useful for matching an existing center distance."
            )

            inp_x2 = gd.addFloatSpinnerCommandInput("x2", "Profile Shift Coefficient x2", "", -1.0, 1.0, 0.05, 0.0)
            inp_x2.tooltip = (
                "Wheel profile shift coefficient. A common range is −0.5 to +0.5.\n"
                "Positive shift can prevent undercut. High values reduce clearance between the wheel tip and worm root. Check the validation report."
            )

            custom_a_input = gd.addValueInput(
                "custom_a", "Center Distance a", "mm", adsk.core.ValueInput.createByString("40.0 mm")
            )
            custom_a_input.isVisible = False
            custom_a_input.tooltip = "Target center distance. Preferred sizes: 40, 50, 63, 80, 100, 125, 160, 200, 250 mm."

            # =================================================================
            # Group 4: Dimensions and Finishing
            # =================================================================
            grp_struct = inputs.addGroupCommandInput("grp_struct", "Dimensions and Finishing")
            grp_struct.isExpanded = True
            gs = grp_struct.children

            calc_init = WormGearMath(m=2.0, z1=1, z2=30, q=10.0)
            init_res = calc_init.to_dict()
            b1_init_str = f"{init_res['worm_length_b1']} mm"
            b2_init_str = f"{init_res['wheel_face_width_b2']} mm"
            chamfer_init_str = f"{init_res['wheel_chamfer_c']} mm"

            inp_b1 = gs.addValueInput("b1", "Worm Thread Length b1", "mm", adsk.core.ValueInput.createByString(b1_init_str))
            inp_b1.tooltip = (
                "Total thread length. The worm is cylindrical, with no shaft extensions, and its model length equals this value.\n"
                "Standard minimum effective length b1 ≥ (11 + 0.06·z2)·m. It must also cover the engagement chord at the wheel throat.\n"
                "The add-in recommends a standard value. Changing module, tooth count, or shift refreshes the recommendation after a manual edit."
            )

            inp_b2 = gs.addValueInput("b2", "Wheel Face Width b2", "mm", adsk.core.ValueInput.createByString(b2_init_str))
            inp_b2.tooltip = (
                "Axial width of the wheel teeth.\n"
                "Standard limits: b2 ≤ 0.75·da1 for z1 ≤ 2, 0.70·da1 for z1 = 3, and 0.67·da1 for z1 ≥ 4.\n"
                "Increasing b2 thins the tooth tips. Validation rejects widths above the limit."
            )

            inp_backlash = gs.addValueInput(
                "backlash", "Normal Backlash jn", "mm", adsk.core.ValueInput.createByString("0.0 mm")
            )
            inp_backlash.tooltip = (
                "Half the backlash is assigned to each part, thinning the teeth for fit and lubrication.\n"
                "0 mm gives theoretical zero backlash. Validation rejects values that remove the tooth thickness."
            )

            inp_chamfer = gs.addValueInput(
                "wheel_chamfer", "Wheel End Chamfer", "mm", adsk.core.ValueInput.createByString(chamfer_init_str)
            )
            inp_chamfer.tooltip = (
                "Chamfer at each outer edge of the wheel. Defaults to 5% of face width.\n"
                "It must be less than half the face width."
            )

            inp_fillet = gs.addValueInput(
                "worm_fillet", "Worm Tip Fillet", "mm", adsk.core.ValueInput.createByString("0.0 mm")
            )
            inp_fillet.tooltip = (
                "Fillet radius for the two helical edges of the worm tooth tip. Set to 0 for sharp edges.\n"
                "The applied radius is capped at 0.35·m to keep the fillets from overlapping.\n"
                "If filleting and chamfering both fail, an error appears. Set the radius to 0 mm and retry."
            )

            # =================================================================
            # Group 5: Design Checks and Drive Parameters
            # =================================================================
            grp_calc = inputs.addGroupCommandInput("grp_calc", "Design Checks and Drive Parameters")
            grp_calc.isExpanded = True
            gc = grp_calc.children

            calc_box = gc.addTextBoxCommandInput("calc_display", "", "", 10, True)
            calc_box.isFullWidth = True
            calc_box.tooltip = (
                "Geometry checks update live. Red errors stop generation. Orange warnings allow it to continue.\n"
                "The wheel uses a loft of conjugate tooth-space sections and a circular cut pattern.\n"
                "The worm uses a helical sweep cut."
            )

            # Populate the initial results.
            update_calculated_display(inputs)

        except Exception:
            ui = adsk.core.Application.get().userInterface
            ui.messageBox(f"Could not initialize the dialog:\n{traceback.format_exc()}")


class WormGearInputChangedHandler(adsk.core.InputChangedEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args: adsk.core.InputChangedEventArgs):
        try:
            inputs = args.inputs
            changed_id = args.input.id

            # Update visibility when the center distance mode changes.
            if changed_id == "dist_mode":
                dist_mode_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("dist_mode"))
                if dist_mode_item and dist_mode_item.selectedItem:
                    is_custom_a = "Specified" in dist_mode_item.selectedItem.name
                    inputs.itemById("x2").isVisible = not is_custom_a
                    inputs.itemById("custom_a").isVisible = is_custom_a

            # Refresh the recommended worm length and wheel face width when key mesh parameters change.
            # Include custom_a so edits in specified center distance mode also refresh
            # b1, b2, and the chamfer for the new center distance.
            if changed_id in ["module", "z1", "z2", "q", "x2", "custom_a"]:
                m_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("module"))
                z1_inp = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z1"))
                z2_inp = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z2"))
                q_inp = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("q"))
                x2_inp = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("x2"))
                a_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("custom_a"))
                if m_inp and z1_inp and z2_inp and q_inp:
                    m_val = m_inp.value * 10.0
                    z1_val = z1_inp.value
                    z2_val = z2_inp.value
                    q_val = q_inp.value
                    # Solve x2 from a in specified center distance mode. Otherwise read x2 directly.
                    a_mode = False
                    dist_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("dist_mode"))
                    if dist_item and dist_item.selectedItem and "Specified" in dist_item.selectedItem.name:
                        a_mode = True
                    if a_mode:
                        x2_val = None
                        a_val = a_inp.value * 10.0 if a_inp else None
                    else:
                        x2_val = x2_inp.value if x2_inp else 0.0
                        a_val = None
                    if m_val > 0 and q_val > 0:
                        w_math, _, _, _, _ = reload_submodules()
                        temp_calc = w_math.WormGearMath(
                            m=m_val, z1=z1_val, z2=z2_val, q=q_val,
                            x2=x2_val, a=a_val
                        )
                        temp_res = temp_calc.to_dict()
                        b1_rec = temp_res["worm_length_b1"]
                        b2_rec = temp_res["wheel_face_width_b2"]

                        b1_item = adsk.core.ValueCommandInput.cast(inputs.itemById("b1"))
                        b2_item = adsk.core.ValueCommandInput.cast(inputs.itemById("b2"))
                        ch_item = adsk.core.ValueCommandInput.cast(inputs.itemById("wheel_chamfer"))
                        if b1_item:
                            b1_item.expression = f"{b1_rec:.1f} mm"
                        if b2_item:
                            b2_item.expression = f"{b2_rec:.1f} mm"
                        if ch_item:
                            ch_item.expression = f"{0.05 * b2_rec:.2f} mm"

                        custom_a_item = adsk.core.ValueCommandInput.cast(inputs.itemById("custom_a"))
                        if custom_a_item and not custom_a_item.isVisible:
                            custom_a_item.expression = f"{temp_res['center_distance_a']:.2f} mm"

            if changed_id == "b2":
                b2_item = adsk.core.ValueCommandInput.cast(inputs.itemById("b2"))
                ch_item = adsk.core.ValueCommandInput.cast(inputs.itemById("wheel_chamfer"))
                if b2_item and ch_item:
                    b2_val = b2_item.value * 10.0
                    if b2_val > 0:
                        ch_item.expression = f"{0.05 * b2_val:.2f} mm"

            update_calculated_display(inputs)
        except Exception:
            pass


class WormGearValidateInputsHandler(adsk.core.ValidateInputsEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args: adsk.core.ValidateInputsEventArgs):
        try:
            inputs = args.inputs
            m_input = adsk.core.ValueCommandInput.cast(inputs.itemById("module"))
            q_input = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("q"))
            z2_input = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z2"))
            z1_input = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z1"))

            # Check values that can get past the spinner limits to avoid unreachable branches.
            if m_input and m_input.value <= 0:
                args.areInputsValid = False
                return
            if q_input and q_input.value <= 2.4:
                args.areInputsValid = False
                return
            if z2_input and z2_input.value < 17:
                args.areInputsValid = False
                return
            if z1_input and not (1 <= z1_input.value <= 6):
                args.areInputsValid = False
                return

            args.areInputsValid = True
        except Exception:
            args.areInputsValid = False


class WormGearCommandExecuteHandler(adsk.core.CommandEventHandler):
    def __init__(self):
        super().__init__()

    def notify(self, args: adsk.core.CommandEventArgs):
        app = adsk.core.Application.get()
        ui = app.userInterface
        try:
            inputs = args.command.commandInputs

            # Read inputs. Fusion stores length.value in cm, so multiply by 10 for mm.
            m_mm = adsk.core.ValueCommandInput.cast(inputs.itemById("module")).value * 10.0
            z1 = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z1")).value
            z2 = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z2")).value
            q = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("q")).value
            alpha_deg = math.degrees(adsk.core.ValueCommandInput.cast(inputs.itemById("alpha")).value)

            target_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("target_comp"))
            target_mode = target_item.selectedItem.name if (target_item and target_item.selectedItem) else "Assembly"

            prof_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("worm_type"))
            worm_type = "ZN" if (prof_item and prof_item.selectedItem and "ZN" in prof_item.selectedItem.name) else "ZA"

            dir_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("direction"))
            direction = "Left" if (dir_item and dir_item.selectedItem and "Left-Hand" in dir_item.selectedItem.name) else "Right"

            qual_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("quality"))
            qual_name = qual_item.selectedItem.name if (qual_item and qual_item.selectedItem) else ""
            # Identify the quality preset by name, independent of the displayed section count.
            if "Ultra" in qual_name:
                quality = "ultra"
            elif "High" in qual_name:
                quality = "fine"
            elif "Fast" in qual_name:
                quality = "fast"
            else:
                quality = "standard"

            dist_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("dist_mode"))
            dist_mode = dist_item.selectedItem.name if (dist_item and dist_item.selectedItem) else ""
            if "Specified" in dist_mode:
                custom_a_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("custom_a"))
                a_target = custom_a_inp.value * 10.0 if custom_a_inp else None
                x2_val = None
            else:
                x2_inp = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("x2"))
                x2_val = x2_inp.value if x2_inp else 0.0
                a_target = None

            b1_item = inputs.itemById("b1")
            b2_item = inputs.itemById("b2")
            b1_mm = adsk.core.ValueCommandInput.cast(b1_item).value * 10.0 if b1_item else None
            b2_mm = adsk.core.ValueCommandInput.cast(b2_item).value * 10.0 if b2_item else None

            backlash_item = inputs.itemById("backlash")
            chamfer_item = inputs.itemById("wheel_chamfer")
            fillet_item = inputs.itemById("worm_fillet")
            backlash_val = adsk.core.ValueCommandInput.cast(backlash_item).value * 10.0 if backlash_item else 0.0
            chamfer_val = adsk.core.ValueCommandInput.cast(chamfer_item).value * 10.0 if chamfer_item else None
            fillet_val = adsk.core.ValueCommandInput.cast(fillet_item).value * 10.0 if fillet_item else 0.0

            # Reload submodules from the current workspace to avoid stale code or paths in the Fusion process.
            w_math, w_builder, g_builder, doc_intent, worm_phase = reload_submodules()

            # Solve the core geometry.
            gear_math = w_math.WormGearMath(
                m=m_mm, z1=z1, z2=z2, q=q,
                x2=x2_val, a=a_target,
                alpha_deg=alpha_deg,
                worm_type=worm_type,
                direction=direction,
                b1=b1_mm,
                b2=b2_mm,
                backlash=backlash_val,
                wheel_chamfer=chamfer_val,
                worm_fillet=fillet_val
            )
            params = gear_math.to_dict()

            # Validate all parameters before modeling. The old validate() only returned errors,
            # so invalid or self-intersecting solids could be reported as successful.
            is_valid, v_errors, v_warnings = gear_math.validate()
            if not is_valid:
                ui.messageBox(
                    "Validation failed. Generation stopped.\n\n"
                    + "\n".join(f"· {e}" for e in v_errors)
                    + ("\n\nWarnings:\n" + "\n".join(f"· {w}" for w in v_warnings) if v_warnings else "")
                )
                return
            if v_warnings:
                ui.messageBox(
                    "Generation can continue with these warnings:\n\n"
                    + "\n".join(f"· {w}" for w in v_warnings)
                )

            # Get the active design.
            design = adsk.fusion.Design.cast(app.activeProduct)
            if not design:
                ui.messageBox("Run this command in the Design workspace.")
                return

            root_comp = design.rootComponent

            # -----------------------------------------------------------------
            # Choose a generation strategy from the document intent.
            #
            # Fusion design intents have different component limits:
            #   Part allows one component for the document.
            #   Assembly supports multiple child components.
            #   Hybrid supports both workflows.
            # Revolute joints require separate components for the worm and wheel.
            # Choose among these strategies:
            #
            #   1) Part: build and position both solids in the root component,
            #                           then report that joints and the motion link were skipped.
            #   2) Assembly: create both components. If component creation fails,
            #                           stop and report a document intent or state error.
            #   3) Hybrid or unknown: use the ordinary generation path.
            #
            # doc_intent.py contains this logic and can be tested outside Fusion.
            # -----------------------------------------------------------------
            doc_kind = doc_intent.classify(design, adsk.fusion.DesignIntentTypes)
            is_multi_part = ("Assembly" in target_mode)

            new_component_failed = [False]

            def _new_sub_component(name, transform):
                """Create and name a component.

                Return (occurrence_or_None, component).
                In a Part design, Fusion disallows child components.
                Build in the root component and return None for the occurrence.
                """
                try:
                    occ = root_comp.occurrences.addNewComponent(transform)
                    comp = occ.component
                    comp.name = name
                    return occ, comp
                except Exception as exc:
                    new_component_failed[0] = True
                    new_component_failed.append(str(exc))
                    return None, root_comp

            def _insert_body(target_comp, transient_body, fallback_name):
                """Insert a temporary or external BRep body into a component.

                For parametric designs, BRepBodies.add requires a targetBaseFeature
                in edit mode. Direct modeling designs can add the body directly.
                Return the inserted body, or None if insertion fails.
                """
                design_is_parametric = False
                try:
                    design_obj = adsk.fusion.Design.cast(target_comp.parentDesign)
                    design_is_parametric = bool(
                        design_obj
                        and design_obj.designType == adsk.fusion.DesignTypes.ParametricDesignType
                    )
                except Exception:
                    design_is_parametric = False

                if not design_is_parametric:
                    new_body = target_comp.bRepBodies.add(transient_body)
                    if new_body is not None:
                        new_body.name = fallback_name
                    return new_body

                base_feat = None
                try:
                    base_feat = target_comp.features.baseFeatures.add()
                    base_feat.startEdit()
                    try:
                        new_body = target_comp.bRepBodies.add(transient_body, base_feat)
                    finally:
                        base_feat.finishEdit()
                except Exception:
                    # Clean up the partial BaseFeature to avoid leaving an empty feature.
                    if base_feat is not None:
                        try:
                            base_feat.deleteMe()
                        except Exception:
                            pass
                    return None

                if new_body is None:
                    return None
                # Assign the name after the caller reacquires the body.
                # The proxy can be invalid after leaving BaseFeature edit mode.
                return new_body

            def _build_into_root(kind, transform=None):
                """For Part designs, build both bodies in the root component.

                Without a separate component, the assembly transform has to be applied
                to the finished body. Otherwise the worm remains at the origin on global Z,
                where its axis coincides with the wheel axis.
                The intended pose crosses the wheel axis at 90°, with the worm at x = a.
                """
                if kind == "WHEEL":
                    body = g_builder.build_worm_wheel(root_comp, params, quality)
                    if body is not None:
                        body.name = f"Wheel_m{m_mm}_z{z2}"
                    return root_comp

                body = w_builder.build_worm(root_comp, params)
                if body is None:
                    return root_comp

                name = f"Worm_m{m_mm}_z{z1}"
                body.name = name

                if transform is None:
                    return root_comp

                # Copy and transform the temporary BRep body, then insert it into the root component.
                mgr = adsk.fusion.TemporaryBRepManager.get()
                moved = mgr.copy(body)
                mgr.transform(moved, transform)

                try:
                    root_comp.features.removeFeatures.add(body)
                except Exception:
                    pass

                new_body = _insert_body(root_comp, moved, name)
                if new_body is None:
                    raise RuntimeError(
                        "The worm was generated but could not be inserted into the root component in its assembly pose "
                        "(BRepBodies.add requires a valid BaseFeature). "
                        "Choose Worm Only, or create a new blank design and retry."
                    )
                return root_comp

            def _no_joint_message(prefix=""):
                return (
                    prefix
                    + "The worm and wheel were generated and positioned at the selected center distance.\n\n"
                    + "The current document is {} and cannot hold multiple components. "
                      "The parts have been positioned without revolute joints or a motion link.\n\n"
                      "The parts are on crossed axes at 90°. The worm is at x = a with its thread crest aligned to the wheel gap. "
                      "To create moving joints, create a blank design and run the generator again.".format(
                          doc_intent.describe(doc_kind)
                      )
                )

            def _abort_message(what, exc_text):
                return (
                    "The {} document should support child components, but creating {} failed.\n"
                    "Underlying error: {}\n\n"
                    "Check the state of the document, "
                    "or create a new blank design and retry.".format(
                        doc_intent.describe(doc_kind), what, exc_text
                    )
                )

            def _fail_detail():
                return new_component_failed[1] if len(new_component_failed) > 1 else "Unknown"

            # Build an assembly or a single part according to the selected output.
            if is_multi_part:
                # 2. Place the worm with an orthonormal transform. Its axis is global Y and its center is (a, 0, 0).
                #    The worm starts in the mesh position.
                a_cm = params["center_distance_a"] * 0.1

                # ---- Worm assembly pose ----
                # 1) The worm and wheel axes cross at 90° in space.
                #      The wheel axis is global Z, the axis of the revolved wheel blank.
                #      The worm axis is global Y, matching the wheel tooth-space construction.
                #      Center distance runs along global X, with the worm at x = a.
                # 2) At z=0, the wheel gap is at θ=0 while the worm helix phase is
                #    pi/z1 (a pz/2 axial shift). Add that phase about the worm axis.
                #
                # Compute the three final orthonormal basis columns and build the matrix in one operation.
                # Composing rotations with Matrix3D.transformBy() can yield a transform
                # that addNewComponent rejects with "invalid argument transform".
                #
                # The columns must form a right-handed orthonormal basis (ax × ay = az),
                # with az (the worm axis) equal to global +Y. A sign error can produce
                # a reflection (det = -1) or a nonorthogonal matrix that Fusion rejects.
                #
                # Verified for every z1 from 1 to 6:
                #   Orthogonal unit axes ✓   ax × ay = az ✓   det = +1 ✓   az = (0,1,0) ✓
                def _make_worm_transform():
                    """Build the worm assembly transform with axis +Y and center (a,0,0).

                    The assembly uses two pure rotations:
                      1) Rotate -90° about global X to map local Z (the worm axis) to global +Y.
                      2) Rotate by phase ψ about global +Y to aim the thread centerline at the wheel gap.
                    worm_phase.worm_basis() returns the three combined basis columns:
                      ax = (-cos ψ, 0,  sin ψ)
                      ay = ( sin ψ, 0,  cos ψ)
                      az = (     0, 1,      0)   worm axis -> global +Y
                    """
                    psi_rad = worm_phase.worm_phase_rad()
                    psi_deg = worm_phase.worm_phase_deg(z1)
                    bx, by, bz = worm_phase.worm_basis(psi_deg, z1)
                    vx = adsk.core.Vector3D.create(bx[0], bx[1], bx[2])   # Worm local X -> global coordinates
                    vy = adsk.core.Vector3D.create(by[0], by[1], by[2])   # Worm local Y -> global coordinates
                    vz = adsk.core.Vector3D.create(bz[0], bz[1], bz[2])   # Worm local Z -> global coordinates (axis)
                    mat = adsk.core.Matrix3D.create()
                    if not mat.setWithCoordinateSystem(
                        adsk.core.Point3D.create(a_cm, 0.0, 0.0), vx, vy, vz
                    ):
                        raise RuntimeError(
                            "Could not create the worm assembly transform (setWithCoordinateSystem returned False)."
                        )
                    return mat, psi_deg

                mat_trans, worm_phase_deg = _make_worm_transform()

                # ---- Part design: Build in the root component without joints ----
                if doc_intent.strategy_for(doc_kind, True) == doc_intent.STRATEGY_PART_NO_JOINTS:
                    _build_into_root("WHEEL")
                    _build_into_root("WORM", mat_trans)
                    ui.messageBox(_no_joint_message())
                    return

                # ---- Create child components ----
                wheel_occ, wheel_comp = _new_sub_component(
                    f"Wheel_m{m_mm}_z{z2}", adsk.core.Matrix3D.create()
                )
                if wheel_occ is None:
                    # ---- Assembly design: Stop if component creation fails ----
                    if doc_kind == doc_intent.ASSEMBLY:
                        raise RuntimeError(_abort_message("wheel component", _fail_detail()))
                    # Other or unknown intent: Build in the root component.
                    _build_into_root("WHEEL")
                    _build_into_root("WORM", mat_trans)
                    ui.messageBox(_no_joint_message())
                    return
                g_builder.build_worm_wheel(wheel_comp, params, quality)

                worm_occ, worm_comp = _new_sub_component(
                    f"Worm_m{m_mm}_z{z1}", mat_trans
                )
                if worm_occ is None:
                    # The wheel component exists but the worm component failed. Document intent and state disagree.
                    if doc_kind == doc_intent.ASSEMBLY:
                        raise RuntimeError(_abort_message("worm component", _fail_detail()))
                    _build_into_root("WORM", mat_trans)
                    ui.messageBox(_no_joint_message())
                    return
                w_builder.build_worm(worm_comp, params)

                # =============================================================
                # 3. Create native Fusion revolute joints and a motion link.
                # Build the assembly constraints with JointOrigin objects.
                # Use root joint origins to avoid extra frame components and coincident origin resets.
                # =============================================================
                try:
                    joints = root_comp.joints
                    motion_links = root_comp.motionLinks

                    # 1) Wheel revolute joint:
                    # Place the local joint origin in wheel_comp on its Z axis.
                    # Place the matching origin in root_comp on global Z.
                    geo_wheel = adsk.fusion.JointGeometry.createByPoint(wheel_comp.originConstructionPoint)
                    jo_wheel_in = wheel_comp.jointOrigins.createInput(geo_wheel)
                    jo_wheel_in.zAxisEntity = wheel_comp.zConstructionAxis
                    jo_wheel_in.xAxisEntity = wheel_comp.xConstructionAxis
                    jo_wheel = wheel_comp.jointOrigins.add(jo_wheel_in)
                    jo_wheel.name = "Wheel Revolute Origin"
                    jo_wheel.isLightBulbOn = False

                    geo_root_wheel = adsk.fusion.JointGeometry.createByPoint(root_comp.originConstructionPoint)
                    jo_root_wheel_in = root_comp.jointOrigins.createInput(geo_root_wheel)
                    jo_root_wheel_in.zAxisEntity = root_comp.zConstructionAxis
                    jo_root_wheel_in.xAxisEntity = root_comp.xConstructionAxis
                    jo_root_wheel = root_comp.jointOrigins.add(jo_root_wheel_in)
                    jo_root_wheel.name = "Wheel Assembly Axis"
                    jo_root_wheel.isLightBulbOn = False

                    jo_wheel_proxy = jo_wheel.createForAssemblyContext(wheel_occ)
                    wheel_j_in = joints.createInput(jo_wheel_proxy, jo_root_wheel)
                    wheel_j_in.setAsRevoluteJointMotion(adsk.fusion.JointDirections.ZAxisJointDirection)
                    wheel_joint = joints.add(wheel_j_in)
                    wheel_joint.name = "Wheel Revolute Joint"

                    # 2) Worm revolute joint:
                    # Place the local joint origin in worm_comp on its cylindrical Z axis.
                    # Place the matching root origin at x = a with global Y as the rotation axis.
                    geo_worm = adsk.fusion.JointGeometry.createByPoint(worm_comp.originConstructionPoint)
                    jo_worm_in = worm_comp.jointOrigins.createInput(geo_worm)
                    jo_worm_in.zAxisEntity = worm_comp.zConstructionAxis
                    jo_worm_in.xAxisEntity = worm_comp.xConstructionAxis
                    jo_worm = worm_comp.jointOrigins.add(jo_worm_in)
                    jo_worm.name = "Worm Revolute Origin"
                    jo_worm.isLightBulbOn = False

                    geo_root_worm = adsk.fusion.JointGeometry.createByPoint(root_comp.originConstructionPoint)
                    jo_root_worm_in = root_comp.jointOrigins.createInput(geo_root_worm)
                    jo_root_worm_in.offsetX = adsk.core.ValueInput.createByReal(a_cm)
                    jo_root_worm_in.zAxisEntity = root_comp.yConstructionAxis
                    jo_root_worm_in.xAxisEntity = root_comp.xConstructionAxis
                    # Match the initial joint angle to the assembly transform.
                    # Aim the worm crest towards global -X to engage the wheel gap.
                    joint_angle_rad = math.radians(worm_phase_deg % 360.0)
                    jo_root_worm_in.angle = adsk.core.ValueInput.createByReal(joint_angle_rad)
                    jo_root_worm = root_comp.jointOrigins.add(jo_root_worm_in)
                    jo_root_worm.name = "Worm Assembly Axis"
                    jo_root_worm.isLightBulbOn = False

                    jo_worm_proxy = jo_worm.createForAssemblyContext(worm_occ)
                    worm_j_in = joints.createInput(jo_worm_proxy, jo_root_worm)
                    worm_j_in.setAsRevoluteJointMotion(adsk.fusion.JointDirections.ZAxisJointDirection)
                    worm_joint = joints.add(worm_j_in)
                    worm_joint.name = "Worm Revolute Joint"

                    # 3) Link the drive ratio.
                    # A 360° worm turn rotates the wheel by 360 * z1 / z2 degrees.
                    #
                    # MotionLink compares angles about each joint axis.
                    # The worm is on +Y and the wheel is on +Z, so take the sign from
                    # the mesh geometry, using the helix direction of the wheel gap:
                    #   dθ_wheel/dz > 0 (right-hand) reverses the link. A negative slope keeps its direction.
                    # This slope is set by params["direction"].
                    #   isReversed = (direction == "Right")
                    # Keep this sign consistent with the worm assembly orientation. If the basis
                    # in mat_trans is changed to reverse the worm axis, flip the sign here as well.
                    # Verify the sign with TestSlotHandedness in test_math.py.
                    ml_input = motion_links.createInput(worm_joint, wheel_joint)
                    ml_input.valueOne = adsk.core.ValueInput.createByString("360 deg")
                    ml_input.valueTwo = adsk.core.ValueInput.createByString(f"{(360.0 * z1 / float(z2)):.4f} deg")
                    ml_input.isReversed = (direction == "Right")
                    ml_link = motion_links.add(ml_input)
                    ml_link.name = f"Worm Drive_{params['ratio_i']:.1f} to 1"
                except Exception as e_joint:
                    ui.messageBox(f"Revolute joint warning:\n{traceback.format_exc()}")

                ui.messageBox(
                    f"Worm gear assembly generated.\n\n"
                    f"Center distance a: {params['center_distance_a']:.2f} mm\n"
                    f"Ratio i: {params['ratio_i']:.2f}:1 (z2 / z1 = {z2} / {z1})\n"
                    f"Lead angle γ: {params['lead_angle_gamma_deg']:.2f}°\n"
                    f"Helix hand: {'Right-hand' if direction == 'Right' else 'Left-hand'}\n"
                    f"Assembly phase: {worm_phase_deg:.1f}° (worm crest aligned to wheel gap)\n"
                    f"Self-locking check: {params['self_locking_status']}\n\n"
                    f"Revolute joints and motion link created. A 360° worm turn rotates the wheel by "
                    f"{360.0 * z1 / float(z2):.4f}°.\n"
                    f"Drag the worm or right-click the motion link in the Browser to animate it."
                )

            elif "Worm Only" in target_mode:
                # Part designs also require a single generated part to be built in the root component.
                if doc_intent.strategy_for(doc_kind, False) == doc_intent.STRATEGY_PART_NO_JOINTS:
                    _build_into_root("WORM")
                    ui.messageBox(
                        "Worm generated.\n\n"
                        f"Tip diameter da1: {params['worm_tip_diameter_da1']:.2f} mm\n"
                        f"Thread length b1: {params['worm_length_b1']:.2f} mm\n"
                        f"Lead angle γ: {params['lead_angle_gamma_deg']:.2f}°\n"
                        f"Helix hand: {'Right-hand' if direction == 'Right' else 'Left-hand'}\n\n"
                        "The {} document contains the worm as a solid in the root component "
                        "without a separate component or assembly joints.".format(
                            doc_intent.describe(doc_kind)
                        )
                    )
                    return

                worm_occ, worm_comp = _new_sub_component(
                    f"Worm_m{m_mm}_z{z1}", adsk.core.Matrix3D.create()
                )
                if worm_occ is None:
                    if doc_kind == doc_intent.ASSEMBLY:
                        raise RuntimeError(_abort_message("worm component", _fail_detail()))
                    _build_into_root("WORM")
                else:
                    w_builder.build_worm(worm_comp, params)
                ui.messageBox(
                    f"Worm generated.\n\n"
                    f"Tip diameter da1: {params['worm_tip_diameter_da1']:.2f} mm\n"
                    f"Thread length b1: {params['worm_length_b1']:.2f} mm\n"
                    f"Lead angle γ: {params['lead_angle_gamma_deg']:.2f}°\n"
                    f"Helix hand: {'Right-hand' if direction == 'Right' else 'Left-hand'}"
                )

            else:
                # Wheel Only
                if doc_intent.strategy_for(doc_kind, False) == doc_intent.STRATEGY_PART_NO_JOINTS:
                    _build_into_root("WHEEL")
                    ui.messageBox(
                        "Wheel generated.\n\n"
                        f"Throat diameter da2: {params['wheel_throat_diameter_da2']:.2f} mm\n"
                        f"Face width b2: {params['wheel_face_width_b2']:.2f} mm\n"
                        f"Teeth z2: {z2}\n\n"
                        "The {} document contains the wheel as a solid in the root component "
                        "without a separate component or assembly joints.".format(
                            doc_intent.describe(doc_kind)
                        )
                    )
                    return

                wheel_occ, wheel_comp = _new_sub_component(
                    f"Wheel_m{m_mm}_z{z2}", adsk.core.Matrix3D.create()
                )
                if wheel_occ is None:
                    if doc_kind == doc_intent.ASSEMBLY:
                        raise RuntimeError(_abort_message("wheel component", _fail_detail()))
                    _build_into_root("WHEEL")
                else:
                    g_builder.build_worm_wheel(wheel_comp, params, quality)
                ui.messageBox(
                    f"Wheel generated.\n\n"
                    f"Throat diameter da2: {params['wheel_throat_diameter_da2']:.2f} mm\n"
                    f"Face width b2: {params['wheel_face_width_b2']:.2f} mm\n"
                    f"Teeth z2: {z2}"
                )

        except Exception:
            ui.messageBox(f"Generation failed:\n{traceback.format_exc()}")


class WormGearCommandDestroyHandler(adsk.core.CommandEventHandler):
    def __init__(self, created_handler=None):
        super().__init__()
        self._created = created_handler

    def notify(self, args: adsk.core.CommandEventArgs):
        """Release handlers owned by the closing command to keep the global list bounded."""
        created = self._created
        if created is None:
            return
        try:
            for h in list(getattr(created, "_batch", []) or []):
                try:
                    if h in handlers:
                        handlers.remove(h)
                except Exception:
                    pass
            created._batch = []
        except Exception:
            pass


def update_calculated_display(inputs: adsk.core.CommandInputs):
    """Read the inputs, solve with WormGearMath, and refresh the live HTML report.

    Show the failure reason in the report when a refresh fails.
    """
    global _last_calc_error
    try:
        m_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("module"))
        z1_inp = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z1"))
        z2_inp = adsk.core.IntegerSpinnerCommandInput.cast(inputs.itemById("z2"))
        q_inp = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("q"))
        alpha_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("alpha"))
        calc_box = adsk.core.TextBoxCommandInput.cast(inputs.itemById("calc_display"))

        if not (m_inp and z1_inp and z2_inp and q_inp and alpha_inp and calc_box):
            return

        m_mm = m_inp.value * 10.0
        z1 = z1_inp.value
        z2 = z2_inp.value
        q = q_inp.value
        alpha_deg = math.degrees(alpha_inp.value)

        dist_mode_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("dist_mode"))
        dist_mode = dist_mode_item.selectedItem.name if (dist_mode_item and dist_mode_item.selectedItem) else ""
        if "Specified" in dist_mode:
            custom_a_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("custom_a"))
            a_val = custom_a_inp.value * 10.0 if custom_a_inp else None
            x2_val = None
        else:
            x2_inp = adsk.core.FloatSpinnerCommandInput.cast(inputs.itemById("x2"))
            x2_val = x2_inp.value if x2_inp else 0.0
            a_val = None

        prof_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("worm_type"))
        worm_type = "ZN" if (prof_item and prof_item.selectedItem and "ZN" in prof_item.selectedItem.name) else "ZA"

        dir_item = adsk.core.DropDownCommandInput.cast(inputs.itemById("direction"))
        direction = "Left" if (dir_item and dir_item.selectedItem and "Left-Hand" in dir_item.selectedItem.name) else "Right"

        b1_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("b1"))
        b2_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("b2"))
        b1_val = b1_inp.value * 10.0 if b1_inp else None
        b2_val = b2_inp.value * 10.0 if b2_inp else None

        backlash_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("backlash"))
        chamfer_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("wheel_chamfer"))
        fillet_inp = adsk.core.ValueCommandInput.cast(inputs.itemById("worm_fillet"))
        backlash_val = backlash_inp.value * 10.0 if backlash_inp else 0.0
        chamfer_val = chamfer_inp.value * 10.0 if chamfer_inp else None
        fillet_val = fillet_inp.value * 10.0 if fillet_inp else 0.0

        if m_mm <= 0 or q <= 2.4:
            calc_box.formattedText = "<font color='red'>Module must be positive and diameter factor q must exceed 2.4.</font>"
            return

        w_math, _, _, _, _ = reload_submodules()
        gear = w_math.WormGearMath(
            m=m_mm, z1=z1, z2=z2, q=q,
            x2=x2_val, a=a_val,
            alpha_deg=alpha_deg,
            worm_type=worm_type,
            direction=direction,
            b1=b1_val,
            b2=b2_val,
            backlash=backlash_val,
            wheel_chamfer=chamfer_val,
            worm_fillet=fillet_val
        )
        calc_box.formattedText = gear.summary_html()
        _last_calc_error = ""

    except Exception as exc:
        # Write the exception to the report so the user can see what failed.
        _last_calc_error = traceback.format_exc()
        try:
            calc_box = adsk.core.TextBoxCommandInput.cast(inputs.itemById("calc_display"))
            if calc_box:
                calc_box.formattedText = (
                    "<font color='red'><b>Live calculation failed:</b> "
                    f"{type(exc).__name__}: {exc}</font><br>"
                    "<font color='#cc8800'>Check input ranges and units.</font>"
                )
        except Exception:
            pass


def run(context):
    """Register the command and open its dialog when the add-in is started manually."""
    ui = None
    try:
        reload_submodules()
        app = adsk.core.Application.get()
        ui = app.userInterface

        # Remove any stale command definition.
        existing_cmd = ui.commandDefinitions.itemById(COMMAND_ID)
        if existing_cmd:
            existing_cmd.deleteMe()

        # Create the command definition using the absolute resources path.
        res_folder = os.path.join(current_dir, "resources")
        cmd_def = ui.commandDefinitions.addButtonDefinition(
            COMMAND_ID, COMMAND_NAME, COMMAND_DESCRIPTION, res_folder
        )

        on_created = WormGearCommandCreatedHandler()
        cmd_def.commandCreated.add(on_created)
        handlers.append(on_created)

        # Add the button to Solid -> Create and promote it to the toolbar.
        # Add the button to Solid -> Create and promote it to the toolbar.
        # For API compatibility, try allToolbarPanels first, then toolbarTabs and workspace panels.
        create_panel = ui.allToolbarPanels.itemById(PANEL_ID)
        if not create_panel:
            solid_ws = ui.workspaces.itemById(WORKSPACE_ID)
            if solid_ws:
                solid_tab = solid_ws.toolbarTabs.itemById("SolidTab")
                if solid_tab:
                    create_panel = solid_tab.toolbarPanels.itemById(PANEL_ID)
                if not create_panel:
                    create_panel = solid_ws.toolbarPanels.itemById(PANEL_ID)

        if create_panel:
            existing_ctrl = create_panel.controls.itemById(COMMAND_ID)
            if existing_ctrl:
                existing_ctrl.deleteMe()

            ctrl = create_panel.controls.addCommand(cmd_def)
            ctrl.isPromoted = True
            ctrl.isPromotedByDefault = True
            ctrl.isVisible = True

        # When the user clicks Run in Scripts and Add-Ins,
        # open the generator dialog immediately.
        is_startup = False
        if isinstance(context, dict):
            is_startup = context.get("IsApplicationStartup", False)

        if not is_startup:
            # Check for an open Design document.
            if app.activeProduct is None or not isinstance(app.activeProduct, adsk.fusion.Design):
                app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
            # Execute the command to open the dialog.
            cmd_def.execute()

    except Exception:
        if ui:
            ui.messageBox(f"Could not start the add-in:\n{traceback.format_exc()}")


def stop(context):
    """Remove toolbar controls when the add-in stops."""
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface

        create_panel = ui.allToolbarPanels.itemById(PANEL_ID)
        if not create_panel:
            solid_ws = ui.workspaces.itemById(WORKSPACE_ID)
            if solid_ws:
                solid_tab = solid_ws.toolbarTabs.itemById("SolidTab")
                if solid_tab:
                    create_panel = solid_tab.toolbarPanels.itemById(PANEL_ID)
                if not create_panel:
                    create_panel = solid_ws.toolbarPanels.itemById(PANEL_ID)

        if create_panel:
            ctrl = create_panel.controls.itemById(COMMAND_ID)
            if ctrl:
                ctrl.deleteMe()

        cmd_def = ui.commandDefinitions.itemById(COMMAND_ID)
        if cmd_def:
            cmd_def.deleteMe()

        global handlers
        handlers.clear()

        # Clear the module cache so the next start loads fresh files.
        for mod_name in ["WormGearGenerator", "gear_builder", "worm_builder", "worm_math"]:
            if mod_name in sys.modules:
                del sys.modules[mod_name]

    except Exception:
        if ui:
            ui.messageBox(f"Could not stop the add-in:\n{traceback.format_exc()}")
