"""Contract tests for host glue with a deliberately small in-memory Fusion model.

These test units, orientation, endpoint sharing, profile classification and dialog
field coverage. They do NOT stand in for Fusion's native sketch solver.
"""
import importlib
import math
from pathlib import Path
import re
import sys
from types import SimpleNamespace, ModuleType
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


class Castable:
    @classmethod
    def cast(cls, entity):
        return entity if isinstance(entity, cls) else None


class Point(Castable):
    def __init__(self, x=0,y=0,z=0):
        self.x,self.y,self.z=x,y,z

    @classmethod
    def create(cls,*args):
        return cls(*args)


class Vector(Point):
    def normalize(self):
        length=math.sqrt(self.x**2+self.y**2+self.z**2)
        self.x/=length;self.y/=length;self.z/=length


class Plane(Castable):
    def __init__(self,origin=None,normal=None):
        self.origin=origin or Point()
        self.normal=normal or Vector(0,0,1)


class Collection:
    def __init__(self,values=()):
        self.values=list(values)

    @property
    def count(self):
        return len(self.values)

    def item(self,index):
        return self.values[index]

    @classmethod
    def create(cls):
        return cls()

    def add(self,item):
        self.values.append(item)
        return True


class Edge(Castable):
    pass


class Face(Castable):
    def __init__(self,origin=None,normal=None):
        self.geometry=Plane(origin,normal)
        self.pointOnFace=self.geometry.origin
        self.evaluator=SimpleNamespace(getNormalAtPoint=lambda p:(True,self.geometry.normal))


class Profile(Castable):
    pass


class Vertex(Castable):
    pass


class Curve(Castable):
    pass


class Sketch(Castable):
    pass


class SketchPoint(Castable):
    def __init__(self,point):
        self.geometry=point
        self.worldGeometry=point


class Handler:
    pass


class Event:
    def __init__(self):
        self.handlers=[]

    def add(self,handler):
        self.handlers.append(handler)

    def remove(self,handler):
        if handler not in self.handlers:
            return False
        self.handlers.remove(handler)
        return True


class Value:
    @staticmethod
    def createByString(expression):
        return str(expression)

    @staticmethod
    def createByReal(value):
        return value


class Field:
    def __init__(self,key,value=None,units=''):
        self.id,self.value,self.units=key,value,units
        self.isEnabled=True
        self._expression=''

    @property
    def expression(self):
        return self._expression

    @expression.setter
    def expression(self,text):
        self._expression=text
        number=float(str(text).split()[0])
        self.value=number/10 if self.units=='mm' else math.radians(number) if self.units=='deg' else number

    @property
    def selectionCount(self):
        return len(getattr(self,'selected',[]))

    def selection(self,index):
        return SimpleNamespace(entity=self.selected[index])

    def addSelection(self,entity):
        self.selected.append(entity)
        return True

    def clearSelection(self):
        self.selected=[]

    def addSelectionFilter(self,value):
        pass

    def setSelectionLimits(self,*args):
        pass


class ListItem:
    def __init__(self,parent,index,name,selected):
        self.parent,self.index,self.name=parent,index,name
        self._selected=selected

    @property
    def isSelected(self):
        return self._selected

    @isSelected.setter
    def isSelected(self,value):
        if value:
            for item in self.parent.values:
                item._selected=False
        self._selected=value


class ListItems(Collection):
    def add(self,name,selected,resource):
        item=ListItem(self,len(self.values),name,selected)
        self.values.append(item)
        return item


class Dropdown(Field):
    def __init__(self,key):
        super().__init__(key)
        self.listItems=ListItems()

    @property
    def selectedItem(self):
        return next(item for item in self.listItems.values if item.isSelected)


class Inputs:
    def addTabCommandInput(self,*args):
        return SimpleNamespace(children=Inputs())

    def addTextBoxCommandInput(self,key,name,text,*args):
        field=Field(key)
        field.formattedText=text
        return field

    def addSelectionInput(self,key,*args):
        field=Field(key)
        field.selected=[]
        return field

    def addDropDownCommandInput(self,key,*args):
        return Dropdown(key)

    def addBoolValueInput(self,key,label,checkbox,resource,value):
        if not checkbox:
            assert (Path(resource)/'16x16.png').is_file()
        return Field(key,value)

    def addValueInput(self,key,name,units,expression):
        field=Field(key,units=units)
        field.expression=expression
        return field

    def addIntegerSpinnerCommandInput(self,key,name,minimum,maximum,step,value):
        return Field(key,value)

    def addStringValueInput(self,key,name,value):
        return Field(key,value)


def install_fake_host():
    package=ModuleType('adsk')
    core=ModuleType('adsk.core')
    fusion=ModuleType('adsk.fusion')
    package.core,package.fusion=core,fusion
    package.doEvents=lambda:None
    for name in ('CommandEventHandler','InputChangedEventHandler','ValidateInputsEventHandler',
                 'CommandCreatedEventHandler'):
        setattr(core,name,Handler)
    core.Point3D=Point
    core.Plane=Plane
    core.ValueInput=Value
    core.ObjectCollection=Collection
    core.DropDownStyles=SimpleNamespace(TextListDropDownStyle=0)
    core.DialogResults=SimpleNamespace(DialogOK=1)
    core.Application=SimpleNamespace(get=lambda:install_fake_host.app)
    fusion.BRepEdge,fusion.BRepFace,fusion.Profile=Edge,Face,Profile
    fusion.BRepVertex,fusion.SketchCurve,fusion.SketchPoint=Vertex,Curve,SketchPoint
    fusion.Sketch=Sketch
    fusion.Design=Castable
    fusion.FeatureOperations=SimpleNamespace(CutFeatureOperation=1)
    fusion.ExtentDirections=SimpleNamespace(PositiveExtentDirection=1,NegativeExtentDirection=-1)
    fusion.DistanceExtentDefinition=SimpleNamespace(create=lambda value:('distance',value))
    fusion.ThroughAllExtentDefinition=SimpleNamespace(create=lambda:('all',))
    sys.modules.update({'adsk':package,'adsk.core':core,'adsk.fusion':fusion})
    return package


fake=install_fake_host()
from LighteningLattice import fusion_geometry as fg
from LighteningLattice import command,settings
from LighteningLattice import LighteningLattice as addin
from LighteningLattice.lib.engine import Config,Region,Scene,generate
from LighteningLattice.lib import geometry as g


class NativeAdapterContract(unittest.TestCase):
    def test_coordinate_roundtrip_on_arbitrary_planes(self):
        for normal in (Vector(0,0,1),Vector(1,0,0),Vector(1,2,3),Vector(-2,1,0.2)):
            face=Face(Point(123,-45,6.7),normal)
            frame=fg.Frame.from_face(face)
            for point in ((0,0),(40,-18),(-200,12)):
                restored=frame.to_2d(frame.to_world(point))
                self.assertAlmostEqual(restored[0],point[0],places=8)
                self.assertAlmostEqual(restored[1],point[1],places=8)
            with self.assertRaisesRegex(ValueError,'same plane'):
                frame.to_2d(frame.to_world((0,0),lift=1))

    def test_unordered_and_reversed_edges_stitch(self):
        parts=[[(0,0),(1,0)],[(1,1),(1,0)],[(0,1),(1,1)],[(0,1),(0,0)]]
        ring=fg.stitch(parts,0.02)
        self.assertEqual(len(ring),4)
        with self.assertRaises(ValueError):
            fg.stitch(parts[:-1],0.02)

    def test_dialog_covers_every_parameter_and_preserves_units(self):
        design=Castable()
        install_fake_host.app=SimpleNamespace(userInterface=object(),activeProduct=design,log=lambda m:None)
        native=SimpleNamespace(commandInputs=Inputs(),inputChanged=Event(),validateInputs=Event(),
                               executePreview=Event(),execute=Event(),destroy=Event(),
                               setDialogInitialSize=lambda *args:None,
                               setDialogMinimumSize=lambda *args:None)
        original=settings.load_settings
        settings.load_settings=lambda:Config()
        try:
            session=command.Session(native)
            self.assertEqual(session.read_config(),Config())
            c=Config(pattern='slot',pitch=18,web=2.5,angle=37,density=1.6,partial=False,seed=123)
            session.apply_config(c)
            self.assertEqual(session.read_config(),c)
            self.assertAlmostEqual(session.inputs['pitch'].value,1.8)
            self.assertAlmostEqual(session.inputs['angle'].value,math.radians(37))
            self.assertTrue(session.inputs['aspect'].isEnabled)
            self.assertFalse(session.inputs['seeds'].isEnabled)
            session.destroy(None)
        finally:
            settings.load_settings=original

    def test_saved_presets_validate_types(self):
        self.assertEqual(settings.config_from_dict({'pitch':17}).pitch,17)
        for value in ('4 mm',None,True):
            with self.assertRaises(ValueError):
                settings.config_from_dict({'pitch':value})

    def test_shared_endpoints_and_closed_native_sketch(self):
        curves=[]
        def add_curve(start,end):
            curve=SimpleNamespace(startSketchPoint=start if isinstance(start,SketchPoint) else SketchPoint(start),
                                  endSketchPoint=end if isinstance(end,SketchPoint) else SketchPoint(end))
            curves.append(curve)
            return curve
        sketch=SimpleNamespace(name='',isComputeDeferred=False,profiles=Collection([1]),
                               modelToSketchSpace=lambda p:p,deleteMe=lambda:None)
        sketch.sketchCurves=SimpleNamespace(
            sketchLines=SimpleNamespace(addByTwoPoints=add_curve),
            sketchArcs=SimpleNamespace(addByThreePoints=lambda a,m,b:add_curve(a,b)),
            sketchCircles=SimpleNamespace(addByCenterRadius=lambda c,r:SimpleNamespace()))
        design=SimpleNamespace(rootComponent=SimpleNamespace(sketches=SimpleNamespace(addWithoutEdges=lambda f:sketch)))
        face=Face()
        frame=fg.Frame.from_face(face)
        result=SimpleNamespace(holes=[[[(0,0),(20,0),(20,10),(0,10)]]])
        actual=fg.write_sketch(design,face,frame,result,Config(),'test',False)
        self.assertIs(actual,sketch)
        self.assertEqual(len(curves),4)
        self.assertIs(curves[-1].endSketchPoint,curves[0].startSketchPoint)
        self.assertAlmostEqual(curves[1].startSketchPoint.geometry.x,2)
        self.assertFalse(sketch.isComputeDeferred)
        self.assertTrue(all(c.isFixed for c in curves))

    def test_cut_excludes_island_and_limits_participant_body(self):
        # Intended cutter is a square annulus. Fusion additionally exposes the
        # square island as a separate profile; selecting all profiles would cut it.
        outer=[(0,0),(50,0),(50,40),(0,40)]
        island=[(20,15),(30,15),(30,25),(20,25)]
        ring_profile=object()
        island_profile=object()
        frame=fg.Frame.from_face(Face())
        body=object()
        request=SimpleNamespace(setTwoSidesExtent=lambda *args:None,setOneSideExtent=lambda *args:None)
        received=[]
        extrudes=SimpleNamespace(createInput=lambda profiles,operation:(received.append(profiles) or request),
                                 add=lambda req:SimpleNamespace())
        design=SimpleNamespace(rootComponent=SimpleNamespace(features=SimpleNamespace(extrudeFeatures=extrudes)))
        sketch=SimpleNamespace(profiles=Collection([ring_profile,island_profile]))
        result=SimpleNamespace(holes=[[outer,island]])
        original=fg.profile_region
        fg.profile_region=lambda p,f,t:Region(outer,[island]) if p is ring_profile else Region(island)
        try:
            fg.cut_sketch(design,sketch,body,frame,result,'through',3)
            self.assertEqual(received[0].values,[ring_profile])
            self.assertEqual(request.participantBodies,[body])
        finally:
            fg.profile_region=original

    def test_blind_cut_direction_enters_body(self):
        outer=[(0,0),(20,0),(20,10),(0,10)]
        face=Face()
        frame=fg.Frame.from_face(face)
        extents=[]
        request=SimpleNamespace(setOneSideExtent=lambda extent,direction:extents.append((extent,direction)))
        extrudes=SimpleNamespace(createInput=lambda *args:request,add=lambda req:SimpleNamespace())
        design=SimpleNamespace(rootComponent=SimpleNamespace(features=SimpleNamespace(extrudeFeatures=extrudes)))
        sketch=SimpleNamespace(profiles=Collection([object()]),referencePlane=face,modelToSketchSpace=lambda p:p)
        result=SimpleNamespace(holes=[[outer]])
        original=fg.profile_region
        fg.profile_region=lambda *args:Region(outer)
        try:
            fg.cut_sketch(design,sketch,object(),frame,result,'blind',3)
            self.assertEqual(extents[-1],(('distance',0.3),-1))
            fg.cut_sketch(design,sketch,object(),frame,result,'blind',3,flip=True)
            self.assertEqual(extents[-1][1],1)
        finally:
            fg.profile_region=original


class RegistrationContract(unittest.TestCase):
    def setUp(self):
        self.definitions, self.panels, self.errors = {}, {}, []
        self.executions, self.activations = [], []
        self.execute_allowed = True
        self.native_commands = []
        definitions, panels = self.definitions, self.panels

        def require_id(identifier):
            # Autodesk core.CommandDefinitions.addButtonDefinition documents this
            # alphabet; the native host rejects dotted identifiers with error 3.
            if not re.fullmatch(r'[A-Za-z0-9_]+', identifier):
                raise RuntimeError('3 : invalid id')

        def add_definition(identifier, name, tooltip, resources):
            require_id(identifier)

            def execute():
                self.executions.append(identifier)
                if not self.execute_allowed:
                    return False
                native = SimpleNamespace(commandInputs=Inputs(),inputChanged=Event(),
                    validateInputs=Event(),executePreview=Event(),execute=Event(),destroy=Event(),
                    setDialogInitialSize=lambda *args:None,setDialogMinimumSize=lambda *args:None)
                self.native_commands.append(native)
                for handler in list(definition.commandCreated.handlers):
                    handler.notify(SimpleNamespace(command=native))
                return True

            definition = SimpleNamespace(id=identifier, commandCreated=Event(),
                execute=execute, deleteMe=lambda: definitions.pop(identifier))
            definitions[identifier] = definition
            return definition

        def add_panel(identifier, name, tab='ToolsTab'):
            require_id(identifier)
            if identifier in panels:
                raise RuntimeError('Panel ID already exists')
            controls = {}

            def add_control(definition):
                control = SimpleNamespace(id=definition.id,
                    deleteMe=lambda: controls.pop(definition.id))
                controls[definition.id] = control
                return control

            panel = SimpleNamespace(tab_id=tab,controls=SimpleNamespace(
                itemById=controls.get, addCommand=add_control),
                deleteMe=lambda: panels.pop(identifier))
            panels[identifier] = panel
            return panel

        solid = SimpleNamespace(activate=lambda:(self.activations.append('SolidTab') or True),
            toolbarPanels=SimpleNamespace(
                itemById=lambda identifier: panels.get(identifier) if panels.get(identifier)
                    and panels[identifier].tab_id=='SolidTab' else None,
                add=lambda identifier,name:add_panel(identifier,name,'SolidTab')))
        workspace = SimpleNamespace(activate=lambda:(self.activations.append('Design') or True),
            toolbarPanels=SimpleNamespace(itemById=panels.get,add=add_panel),
            toolbarTabs=SimpleNamespace(itemById=lambda identifier:solid if identifier=='SolidTab' else None))
        self.ui = SimpleNamespace(commandDefinitions=SimpleNamespace(
            itemById=definitions.get, addButtonDefinition=add_definition),
            workspaces=SimpleNamespace(itemById=lambda identifier: workspace),
            messageBox=lambda message,*args:self.errors.append(message))
        self.app = SimpleNamespace(userInterface=self.ui,activeProduct=Castable(),
            activeEditObject=None,log=self.errors.append)
        install_fake_host.app = self.app
        self.original_load_settings = settings.load_settings
        settings.load_settings=lambda:Config()

    def tearDown(self):
        settings.load_settings=self.original_load_settings
        command.close_sessions()
        addin._handlers.clear()

    def test_manual_run_opens_dialog_and_places_button_on_solid_tab(self):
        addin.run({'IsApplicationStartup':False})
        self.assertEqual(self.errors, [])
        self.assertIn(addin.COMMAND_ID,self.definitions)
        self.assertEqual(self.panels[addin.PANEL_ID].tab_id,'SolidTab')
        self.assertTrue(self.panels[addin.PANEL_ID].controls.itemById(addin.COMMAND_ID).isPromoted)
        self.assertEqual(self.executions,[addin.COMMAND_ID])
        self.assertEqual(len(command._sessions),1)
        self.assertEqual(command._sessions[0].command.okButtonText,'Generate')
        self.assertIn('face',command._sessions[0].inputs)
        self.assertEqual(self.activations,['Design','SolidTab'])
        addin.stop(None)
        self.assertEqual(self.errors,[])
        self.assertEqual(self.definitions,{})
        self.assertEqual(self.panels,{})

    def test_application_startup_only_registers_ui(self):
        self.app.activeProduct=None
        addin.run({'IsApplicationStartup':True})
        self.assertEqual(self.errors,[])
        self.assertEqual(self.panels[addin.PANEL_ID].tab_id,'SolidTab')
        self.assertEqual(self.executions,[])
        self.assertEqual(self.activations,[])

    def test_manual_start_without_design_gives_visible_guidance(self):
        self.app.activeProduct=None
        addin.run({'IsApplicationStartup':False})
        self.assertEqual(self.executions,[])
        self.assertTrue(any('design document' in message for message in self.errors))

    def test_failed_command_dispatch_gives_visible_error(self):
        self.execute_allowed=False
        addin.run({'IsApplicationStartup':False})
        self.assertEqual(self.executions,[addin.COMMAND_ID])
        self.assertTrue(any('dialog' in message for message in self.errors))

    def test_sketch_edit_mode_gives_guidance_without_leaving_the_sketch(self):
        self.app.activeEditObject=Sketch()
        addin.run({'IsApplicationStartup':False})
        self.assertEqual(self.executions,[])
        self.assertEqual(self.activations,[])
        self.assertTrue(any('Finish Sketch' in message for message in self.errors))

    def test_repeated_start_does_not_duplicate_command_handlers(self):
        addin.run({'IsApplicationStartup':True})
        addin.run({'IsApplicationStartup':True})
        self.assertEqual(self.errors,[])
        self.assertEqual(len(self.definitions[addin.COMMAND_ID].commandCreated.handlers),1)


if __name__=='__main__':
    unittest.main()
