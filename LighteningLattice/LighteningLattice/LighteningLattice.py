"""Fusion add-in entry point. Installed folder and entry point must share this name."""
import os
import traceback
import adsk.core
import adsk.fusion
from . import command

# Fusion UI identifiers only accept ASCII letters, digits and underscores.
COMMAND_ID = "LighteningLattice_Generate_v1"
PANEL_ID = "LighteningLattice_Panel_v1"
_handlers = []


def run(context):
    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        workspace = ui.workspaces.itemById("FusionSolidEnvironment")
        if not workspace:
            raise RuntimeError("Design workspace unavailable. Open a Fusion design document first.")
        solid_tab = workspace.toolbarTabs.itemById("SolidTab")
        if not solid_tab:
            raise RuntimeError("The Solid tab is unavailable. The Lightening Lattice command could not be registered.")
        definition = ui.commandDefinitions.itemById(COMMAND_ID)
        if not definition:
            resources = os.path.join(os.path.dirname(__file__), "resources")
            definition = ui.commandDefinitions.addButtonDefinition(
                COMMAND_ID, "Lightening Lattice", "Select a planar face, keepouts, and a lattice pattern to create closed profiles for an extrude cut.", resources)
        # Starting again in the same session must not open multiple dialogs.
        for existing in _handlers:
            definition.commandCreated.remove(existing)
        _handlers.clear()
        handler = command.CreatedHandler()
        definition.commandCreated.add(handler)
        _handlers.append(handler)
        # Workspace.toolbarPanels.add defaults to Tools, even for the Design
        # workspace. Create through SolidTab so the visible location is explicit.
        panel = solid_tab.toolbarPanels.itemById(PANEL_ID)
        if not panel:
            legacy = workspace.toolbarPanels.itemById(PANEL_ID)
            if legacy:
                legacy_control = legacy.controls.itemById(COMMAND_ID)
                if legacy_control:
                    legacy_control.deleteMe()
                if legacy.controls.count:
                    raise RuntimeError("The old Lightening Lattice panel contains other commands. Restart Fusion and run the add-in again.")
                legacy.deleteMe()
            panel = solid_tab.toolbarPanels.add(PANEL_ID, "Lightening Lattice")
        if not panel:
            raise RuntimeError("Could not create the Lightening Lattice panel on the Solid tab.")
        if not panel.controls.itemById(COMMAND_ID):
            control = panel.controls.addCommand(definition)
            if not control:
                raise RuntimeError("Could not create the Lightening Lattice command.")
            control.isPromoted = True
            control.isPromotedByDefault = True
        # Automatic startup should register the toolbar quietly. An explicit Run
        # should visibly open the generator instead of requiring another click.
        if context and context.get("IsApplicationStartup", False):
            return
        if adsk.fusion.Sketch.cast(app.activeEditObject):
            ui.messageBox("You are editing a sketch. Click Finish Sketch, then open "
                          "Solid → Lightening Lattice → Lightening Lattice and select a planar face.",
                          "Lightening Lattice")
            return
        if not workspace.activate():
            raise RuntimeError("Could not switch to Design. Open a design document and click Lightening Lattice.")
        if not solid_tab.activate():
            raise RuntimeError("Could not open the Solid tab. Click Lightening Lattice in the Design workspace.")
        if not adsk.fusion.Design.cast(app.activeProduct):
            ui.messageBox("Lightening Lattice is loaded. Open or create a design document, then choose "
                          "Solid → Lightening Lattice → Lightening Lattice.", "Lightening Lattice")
            return
        if not definition.execute():
            raise RuntimeError("Could not open the Lightening Lattice dialog. Close other modal dialogs, then choose "
                               "Solid → Lightening Lattice → Lightening Lattice.")
    except Exception:
        if ui:
            ui.messageBox("Lightening Lattice failed to load:\n" + traceback.format_exc())


def stop(context):
    try:
        command.close_sessions()
        ui = adsk.core.Application.get().userInterface
        workspace = ui.workspaces.itemById("FusionSolidEnvironment")
        panel = workspace.toolbarPanels.itemById(PANEL_ID) if workspace else None
        if panel:
            control = panel.controls.itemById(COMMAND_ID)
            if control:
                control.deleteMe()
            panel.deleteMe()
        definition = ui.commandDefinitions.itemById(COMMAND_ID)
        if definition:
            definition.deleteMe()
        _handlers.clear()
    except Exception:
        adsk.core.Application.get().log(traceback.format_exc())
