# Author: Jeremy
#Description-Draws an optimized involute gear profile (With Origin, Backlash, and Tip Fillet).

import adsk.core, adsk.fusion, adsk.cam, traceback
import math

# Keep event handler references alive.
_handlers = []

def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui  = app.userInterface

        # Remove the previous command definition.
        cmdDef = ui.commandDefinitions.itemById('cmdAdvancedGearFillet')
        if cmdDef:
            cmdDef.deleteMe()

        cmdDef = ui.commandDefinitions.addButtonDefinition('cmdAdvancedGearFillet', 'Spur Gear Generator', 'Generate an involute gear profile with an optional center, backlash, and root and tip fillets.', '')

        onCommandCreated = GearCommandCreatedHandler()
        cmdDef.commandCreated.add(onCommandCreated)
        _handlers.append(onCommandCreated)

        cmdDef.execute()
        adsk.autoTerminate(False)

    except:
        if ui:
            ui.messageBox('Failed:\n{}'.format(traceback.format_exc()))

def stop(context):
    try:
        app = adsk.core.Application.get()
        ui  = app.userInterface
        cmdDef = ui.commandDefinitions.itemById('cmdAdvancedGearFillet')
        if cmdDef:
            cmdDef.deleteMe()
    except:
        if ui:
            ui.messageBox('Failed:\n{}'.format(traceback.format_exc()))

class GearCommandCreatedHandler(adsk.core.CommandCreatedEventHandler):
    def __init__(self):
        super().__init__()
    
    def notify(self, args):
        try:
            cmd = args.command
            inputs = cmd.commandInputs
            
            # --- Default parameters ---
            defaultModule = 2.0  
            defaultTeeth = 20
            defaultPressureAngle = 20.0 
            defaultShift = 0.0 
            defaultAddendumFactor = 1.0 
            defaultClearanceFactor = 0.25 
            defaultBacklash = 0.1 
            defaultRootFillet = 0.2
            defaultTipFillet = 0.0

            # --- Build the dialog ---
            
            # 0. Select the center.
            selInput = inputs.addSelectionInput('centerPoint', 'Center Point (Optional)', 'Select a point for the gear center, or leave this blank to use the sketch origin.')
            selInput.addSelectionFilter('SketchPoints') 
            selInput.addSelectionFilter('ConstructionPoints') 
            selInput.addSelectionFilter('Vertices') 
            selInput.setSelectionLimits(0, 1) 

            # 1. Module
            inputs.addValueInput('module', 'Module (m)', 'mm', adsk.core.ValueInput.createByReal(defaultModule / 10.0)) 
            
            # 2. Tooth count
            inputs.addIntegerSpinnerCommandInput('teeth', 'Teeth (z)', 3, 500, 1, defaultTeeth)
            
            # 3. Pressure angle
            inputs.addValueInput('pressureAngle', 'Pressure Angle (α)', 'deg', adsk.core.ValueInput.createByReal(math.radians(defaultPressureAngle)))
            
            # 4. Profile shift coefficient
            inputs.addValueInput('shift', 'Profile Shift Coefficient (x)', '', adsk.core.ValueInput.createByReal(defaultShift))
            
            # 5. Backlash
            inputs.addValueInput('backlash', 'Tooth Thinning / Backlash (j)', 'mm', adsk.core.ValueInput.createByReal(defaultBacklash / 10.0))

            # 6. Addendum coefficient
            inputs.addValueInput('addendumFactor', 'Addendum Coefficient (ha*)', '', adsk.core.ValueInput.createByReal(defaultAddendumFactor))
            
            # 7. Clearance coefficient
            inputs.addValueInput('clearanceFactor', 'Clearance Coefficient (c*)', '', adsk.core.ValueInput.createByReal(defaultClearanceFactor))

            # 8. Root fillet radius
            inputs.addValueInput('rootFillet', 'Root Fillet Radius (Rf)', 'mm', adsk.core.ValueInput.createByReal(defaultRootFillet / 10.0))
            
            # 9. Tip fillet radius
            inputs.addValueInput('tipFillet', 'Tip Fillet Radius (Rt)', 'mm', adsk.core.ValueInput.createByReal(defaultTipFillet / 10.0))

            onExecute = GearCommandExecuteHandler()
            cmd.execute.add(onExecute)
            _handlers.append(onExecute)
        except:
            if adsk.core.Application.get().userInterface:
                adsk.core.Application.get().userInterface.messageBox('UI Error:\n{}'.format(traceback.format_exc()))

class GearCommandExecuteHandler(adsk.core.CommandEventHandler):
    def __init__(self):
        super().__init__()
    
    def notify(self, args):
        try:
            app = adsk.core.Application.get()
            ui  = app.userInterface
            
            if not app.activeEditObject or not isinstance(app.activeEditObject, adsk.fusion.Sketch):
                ui.messageBox('Create a sketch and enter sketch edit mode first.')
                return

            sketch = app.activeEditObject
            inputs = args.command.commandInputs

            # --- Read geometry parameters ---
            mod = inputs.itemById('module').value 
            z = inputs.itemById('teeth').value
            alpha = inputs.itemById('pressureAngle').value 
            x = inputs.itemById('shift').value
            backlash = inputs.itemById('backlash').value 
            
            ha_star = inputs.itemById('addendumFactor').value
            c_star = inputs.itemById('clearanceFactor').value
            
            root_fillet_r = inputs.itemById('rootFillet').value 
            tip_fillet_r = inputs.itemById('tipFillet').value 

            # --- Get the center point ---
            center_geo = adsk.core.Point3D.create(0, 0, 0)
            sel_input = inputs.itemById('centerPoint')
            
            if sel_input.selectionCount > 0:
                ent = sel_input.selection(0).entity
                world_point = None
                if hasattr(ent, 'worldGeometry'): world_point = ent.worldGeometry
                elif hasattr(ent, 'geometry'): world_point = ent.geometry
                
                if world_point:
                    center_geo = sketch.modelToSketchSpace(world_point)

            self.draw_gear(sketch, center_geo, mod, z, alpha, x, backlash, ha_star, c_star, root_fillet_r, tip_fillet_r)

        except:
            if adsk.core.Application.get().userInterface:
                adsk.core.Application.get().userInterface.messageBox('Execute Failed:\n{}'.format(traceback.format_exc()))

    def draw_gear(self, sketch, center_pt, mod, z, alpha, x, backlash, ha_star, c_star, root_fillet_r, tip_fillet_r):
        sketch.isComputeDeferred = True 
        
        splines = sketch.sketchCurves.sketchFittedSplines
        lines = sketch.sketchCurves.sketchLines
        arcs = sketch.sketchCurves.sketchArcs

        # --- A. Basic geometry (cm) ---
        r_pitch = (mod * z) / 2.0
        r_base = r_pitch * math.cos(alpha)
        r_tip = r_pitch + mod * (ha_star + x)
        r_root = r_pitch - mod * (ha_star + c_star - x)

        inv_alpha = math.tan(alpha) - alpha
        
        angle_half_thick_pitch = (math.pi / (2.0 * z)) + (2.0 * x * math.tan(alpha) / z)
        angle_reduction_per_side = (backlash / 2.0) / r_pitch
        angle_half_thick_pitch -= angle_reduction_per_side

        angle_pitch = 2.0 * math.pi / z
        angle_to_root_mid = angle_pitch / 2.0 

        # --- B. Calculate key points for one tooth relative to (0, 0) ---
        
        def get_inv_point(r_curr, is_right):
            if r_curr <= r_base: alpha_r = 0.0
            else: alpha_r = math.acos(r_base / r_curr)
            inv_r = math.tan(alpha_r) - alpha_r
            delta = angle_half_thick_pitch + inv_alpha - inv_r
            angle = (math.pi/2.0) - delta if is_right else (math.pi/2.0) + delta
            return adsk.core.Point3D.create(r_curr * math.cos(angle), r_curr * math.sin(angle), 0)

        base_points_left = []
        base_points_right = []
        num_points = 5 
        start_r_inv = max(r_base, r_root)
        
        for i in range(num_points + 1):
            r_curr = start_r_inv + (r_tip - start_r_inv) * (i / float(num_points))
            base_points_left.append(get_inv_point(r_curr, False))
            base_points_right.append(get_inv_point(r_curr, True))

        pt_tip_mid = adsk.core.Point3D.create(0, r_tip, 0)

        # Undercut logic
        has_undercut = r_base > (r_root + 0.001)
        pt_root_left_undercut = None
        pt_root_right_undercut = None

        if has_undercut:
            p0 = base_points_left[0]
            ang = math.atan2(p0.y, p0.x)
            pt_root_left_undercut = adsk.core.Point3D.create(r_root*math.cos(ang), r_root*math.sin(ang), 0)
            p0 = base_points_right[0]
            ang = math.atan2(p0.y, p0.x)
            pt_root_right_undercut = adsk.core.Point3D.create(r_root*math.cos(ang), r_root*math.sin(ang), 0)

        # Root mid points
        ang_root_mid_l = (math.pi/2.0) + angle_to_root_mid
        pt_root_mid_l = adsk.core.Point3D.create(r_root*math.cos(ang_root_mid_l), r_root*math.sin(ang_root_mid_l), 0)
        ang_root_mid_r = (math.pi/2.0) - angle_to_root_mid
        pt_root_mid_r = adsk.core.Point3D.create(r_root*math.cos(ang_root_mid_r), r_root*math.sin(ang_root_mid_r), 0)

        # --- C. Coordinate transform ---
        def transform_pt(pt, theta):
            c = math.cos(theta)
            s = math.sin(theta)
            x_rot = pt.x * c - pt.y * s
            y_rot = pt.x * s + pt.y * c
            return adsk.core.Point3D.create(x_rot + center_pt.x, y_rot + center_pt.y, 0)

        def transform_points(pts, theta):
            return [transform_pt(p, theta) for p in pts]

        # --- D. Draw each tooth ---
        for i in range(z):
            theta = i * angle_pitch 

            # 1. Transform the coordinates.
            curr_pts_left = transform_points(base_points_left, theta)
            curr_pts_right = transform_points(base_points_right, theta)
            curr_pt_tip = transform_pt(pt_tip_mid, theta)
            
            curr_root_mid_l = transform_pt(pt_root_mid_l, theta)
            curr_root_mid_r = transform_pt(pt_root_mid_r, theta)

            # 2. Draw the involutes.
            coll_l = adsk.core.ObjectCollection.create()
            for p in curr_pts_left: coll_l.add(p)
            spline_l = splines.add(coll_l)

            coll_r = adsk.core.ObjectCollection.create()
            for p in curr_pts_right: coll_r.add(p)
            spline_r = splines.add(coll_r)

            # 3. Draw the tip arc.
            # Save the endpoints as initial guesses for the fillets.
            tip_corner_l = spline_l.endSketchPoint.geometry
            tip_corner_r = spline_r.endSketchPoint.geometry
            
            arc_tip = arcs.addByThreePoints(spline_l.endSketchPoint, curr_pt_tip, spline_r.endSketchPoint)

            # Tip fillets
            if tip_fillet_r > 0.001:
                try:
                    # Left tip fillet
                    arcs.addFillet(spline_l, tip_corner_l, arc_tip, tip_corner_l, tip_fillet_r)
                except: pass

                try:
                    # Right tip fillet
                    arcs.addFillet(spline_r, tip_corner_r, arc_tip, tip_corner_r, tip_fillet_r)
                except: pass

            # 4. Join the root.
            leg_l_end = spline_l.startSketchPoint
            leg_r_end = spline_r.startSketchPoint
            
            obj_for_fillet_l = spline_l 
            obj_for_fillet_r = spline_r

            if has_undercut:
                curr_undercut_l = transform_pt(pt_root_left_undercut, theta)
                curr_undercut_r = transform_pt(pt_root_right_undercut, theta)
                
                line_l = lines.addByTwoPoints(leg_l_end, curr_undercut_l)
                line_r = lines.addByTwoPoints(leg_r_end, curr_undercut_r)
                
                leg_l_end = line_l.endSketchPoint
                leg_r_end = line_r.endSketchPoint
                
                obj_for_fillet_l = line_l 
                obj_for_fillet_r = line_r

            # 5. Draw the root arc.
            ang_start_l = math.atan2(leg_l_end.geometry.y - center_pt.y, leg_l_end.geometry.x - center_pt.x)
            ang_end_l = math.atan2(curr_root_mid_l.y - center_pt.y, curr_root_mid_l.x - center_pt.x)
            
            diff = ang_end_l - ang_start_l
            while diff <= -math.pi: diff += 2*math.pi
            while diff > math.pi: diff -= 2*math.pi
            ang_mid_l = ang_start_l + diff/2.0
            
            pt_mid_arc_l = adsk.core.Point3D.create(
                center_pt.x + r_root*math.cos(ang_mid_l), 
                center_pt.y + r_root*math.sin(ang_mid_l), 0)
            
            arc_root_l = arcs.addByThreePoints(leg_l_end, pt_mid_arc_l, curr_root_mid_l)

            ang_start_r = math.atan2(leg_r_end.geometry.y - center_pt.y, leg_r_end.geometry.x - center_pt.x)
            ang_end_r = math.atan2(curr_root_mid_r.y - center_pt.y, curr_root_mid_r.x - center_pt.x)
            
            diff = ang_end_r - ang_start_r
            while diff <= -math.pi: diff += 2*math.pi
            while diff > math.pi: diff -= 2*math.pi
            ang_mid_r = ang_start_r + diff/2.0
            
            pt_mid_arc_r = adsk.core.Point3D.create(
                center_pt.x + r_root*math.cos(ang_mid_r), 
                center_pt.y + r_root*math.sin(ang_mid_r), 0)
            
            arc_root_r = arcs.addByThreePoints(leg_r_end, pt_mid_arc_r, curr_root_mid_r)

            # 6. Add root fillets.
            if root_fillet_r > 0.001:
                try:
                    arcs.addFillet(obj_for_fillet_l, leg_l_end.geometry, arc_root_l, leg_l_end.geometry, root_fillet_r)
                except: pass 

                try:
                    arcs.addFillet(obj_for_fillet_r, leg_r_end.geometry, arc_root_r, leg_r_end.geometry, root_fillet_r)
                except: pass

        sketch.isComputeDeferred = False