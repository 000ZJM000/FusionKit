"""Check the used API surface against Autodesk's locally installed Python wrappers.

This catches misspelled/removed API members without claiming native host execution.
"""
import ast
import os
from pathlib import Path

REQUIRED = {
    'core': {
        'Command': ['setDialogInitialSize','setDialogMinimumSize','okButtonText','commandInputs',
                    'inputChanged','executePreview','execute','destroy','validateInputs'],
        'CommandInputs': ['addTabCommandInput','addSelectionInput','addBoolValueInput',
                         'addValueInput','addDropDownCommandInput','addTextBoxCommandInput',
                         'addIntegerSpinnerCommandInput','addStringValueInput'],
        'BoolValueCommandInput': ['text','value'],
        'SelectionCommandInput': ['selectionCount','selection','clearSelection','addSelection',
                                  'setSelectionLimits','addSelectionFilter'],
        'CommandEventArgs': ['executeFailed','executeFailedMessage','isValidResult'],
        'FileDialog': ['title','filter','initialFilename','filename','showSave','showOpen'],
        'CurveEvaluator3D': ['getParameterExtents','getStrokes'],
        'Application': ['get','log','activeEditObject'],
        'CommandDefinition': ['execute','commandCreated'],
        'CommandCreatedEvent': ['add','remove'],
        'Workspace': ['activate','toolbarTabs'],
        'ToolbarTab': ['activate','toolbarPanels'],
        'ValueInput': ['createByString','createByReal'],
        'ToolbarPanels': ['add'],
        'ToolbarPanel': ['controls','deleteMe'],
        'ProgressDialog': ['show','hide','wasCancelled','progressValue','isCancelButtonShown'],
    },
    'fusion': {
        'Sketches': ['addWithoutEdges'],
        'Sketch': ['modelToSketchSpace','sketchToModelSpace','isComputeDeferred','profiles',
                   'areProfilesShown','isLightBulbOn','referencePlane','attributes','deleteMe'],
        'SketchArcs': ['addByThreePoints'],
        'SketchLines': ['addByTwoPoints'],
        'SketchCircles': ['addByCenterRadius'],
        'SketchCurve': ['isFixed','isConstruction'],
        'BRepFace': ['geometry','loops','body','entityToken','evaluator','pointOnFace'],
        'BRepLoop': ['edges','isOuter'],
        'Profile': ['profileLoops','parentSketch'],
        'ProfileCurve': ['geometry'],
        'CustomGraphicsGroup': ['addLines','isSelectable','deleteMe'],
        'CustomGraphicsLines': ['color','weight'],
        'CustomGraphicsCoordinates': ['create'],
        'CustomGraphicsSolidColorEffect': ['create'],
        'ExtrudeFeatureInput': ['setTwoSidesExtent','setOneSideExtent','participantBodies'],
        'ThroughAllExtentDefinition': ['create'],
        'DistanceExtentDefinition': ['create'],
        'Design': ['rootComponent','findEntityByToken'],
    }
}


def main():
    production=Path(os.environ['LOCALAPPDATA'])/'Autodesk'/'webdeploy'/'production'
    wrappers=list(production.glob('*/API/Python/packages/adsk/fusion.py'))
    if not wrappers:
        raise SystemExit('Fusion SDK Python wrappers not found')
    folder=max(wrappers,key=lambda p:p.stat().st_mtime).parent
    total=0
    for namespace,requirements in REQUIRED.items():
        tree=ast.parse((folder/(namespace+'.py')).read_text(encoding='utf-8'))
        classes={node.name:node for node in tree.body if isinstance(node,ast.ClassDef)}
        assigned={name:set() for name in classes}
        for node in tree.body:
            if isinstance(node,ast.Assign):
                for target in node.targets:
                    if isinstance(target,ast.Attribute) and isinstance(target.value,ast.Name):
                        if target.value.id in assigned:
                            assigned[target.value.id].add(target.attr)

        def members(name):
            node=classes[name]
            result={n.name for n in node.body if isinstance(n,ast.FunctionDef)}|assigned[name]
            for base in node.bases:
                if isinstance(base,ast.Name) and base.id in classes:
                    result |= members(base.id)
            return result

        for name,required in requirements.items():
            actual=members(name)
            for member in required:
                if member not in actual:
                    raise AssertionError(f'Missing API: adsk.{namespace}.{name}.{member}')
                total+=1
    print(f'PASS: {total} required API members present in {folder}')


if __name__=='__main__':
    main()
