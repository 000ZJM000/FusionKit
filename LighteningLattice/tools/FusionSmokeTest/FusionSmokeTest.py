"""Run manually from Fusion Scripts and Add-Ins; creates a NEW unsaved document.

Leaves the test document open for inspection and writes a local JSON report.
Never modifies the document that was open before the test.
"""
import importlib
import json
from pathlib import Path
import sys
import traceback
import adsk.core
import adsk.fusion


def run(context):
    app=adsk.core.Application.get()
    ui=app.userInterface
    project_root=Path(__file__).resolve().parents[2]
    output=project_root/'test-output'/'host-test.json'
    report={'status':'running','cases':[]}
    try:
        location=project_root
        if not (location/'LighteningLattice'/'LighteningLattice.manifest').is_file():
            raise RuntimeError('Keep FusionSmokeTest inside the complete project tools folder.')
        sys.path.insert(0,str(location))
        try:
            engine=importlib.import_module('LighteningLattice.lib.engine')
            geometry=importlib.import_module('LighteningLattice.fusion_geometry')
        finally:
            sys.path.remove(str(location))
        document=app.documents.add(adsk.core.DocumentTypes.FusionDesignDocumentType)
        design=adsk.fusion.Design.cast(app.activeProduct)
        root=design.rootComponent
        for index,pattern in enumerate(('hex','triangle','square','diamond','circle','slot','voronoi','pocket')):
            x,y=(index%4)*14,(index//4)*10
            blank=root.sketches.add(root.xYConstructionPlane)
            blank.sketchCurves.sketchLines.addTwoPointRectangle(
                adsk.core.Point3D.create(x,y,0),adsk.core.Point3D.create(x+12,y+8,0))
            request=root.features.extrudeFeatures.createInput(blank.profiles.item(0),
                adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
            request.setOneSideExtent(adsk.fusion.DistanceExtentDefinition.create(
                adsk.core.ValueInput.createByReal(0.3)),adsk.fusion.ExtentDirections.PositiveExtentDirection)
            body=root.features.extrudeFeatures.add(request).bodies.item(0)
            body.name=pattern
            face=max(geometry.items(body.faces),key=lambda f:f.pointOnFace.z)
            config=engine.Config(pattern=pattern,pitch=14)
            frame,scene=geometry.read_scene(face,{},config)
            # Protected island deliberately exercises cut-profile filtering.
            x2,y2=frame.to_2d(adsk.core.Point3D.create(x+6,y+4,0.3))
            scene.avoids=[engine.Region([(x2-8,y2-8),(x2+8,y2-8),(x2+8,y2+8),(x2-8,y2+8)])]
            if pattern=='pocket':
                config.bridge_islands=False
            result=engine.generate(scene,config)
            sketch=geometry.write_sketch(design,face,frame,result,config,'Host test · '+pattern,True)
            profile_count=sketch.profiles.count
            feature=geometry.cut_sketch(design,sketch,body,frame,result,'through',3,source_face=face)
            report['cases'].append({'pattern':pattern,'holes':len(result.holes),
                                    'native_profiles':profile_count,'cut_health':int(feature.healthState)})
            blank.isLightBulbOn=False
        app.activeViewport.fit()
        report['status']='passed'
        report['note']='Native sketches and through cuts succeeded. Test document remains unsaved.'
        ui.messageBox('Fusion smoke test passed: all 8 patterns produced sketches and through cuts.\nThe test document is unsaved.\n'+str(output),
                      'Lightening Lattice Smoke Test')
    except Exception:
        report['status']='failed'
        report['error']=traceback.format_exc()
        ui.messageBox('Fusion smoke test failed:\n'+report['error'],'Lightening Lattice Smoke Test')
    finally:
        output.parent.mkdir(parents=True,exist_ok=True)
        output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
