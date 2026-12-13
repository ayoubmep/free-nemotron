# -*- coding: utf-8 -*-
"""Press the D5 Live Sync buttons in Revit's ribbon from code.

The D5 plugin has no public API, but its ribbon buttons are ordinary Revit commands,
so they can be posted like a click:

    import d5_sync
    result = d5_sync.press(uiapp, "Start D5")     # then "Sync Model", "Sync Cameras"

Revit runs a posted command only after the script returns, so press ONE button per
run and read `d5_sync.state()` in the next run to see what happened.
D5 syncs the active view, so open a 3D view first: `d5_sync.open_view(uidoc, name)`.
"""
import clr
clr.AddReference('AdWindows')
import Autodesk.Windows as AW
try:
    from pyrevit.api import DB, UI
except ImportError:      # any other bridge that runs Python inside Revit
    import clr
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    from Autodesk.Revit import DB, UI

TAB_ID = "D5 Render"


def _buttons():
    found = {}
    for tab in AW.ComponentManager.Ribbon.Tabs:
        if str(tab.Id or "") != TAB_ID:
            continue
        for panel in tab.Panels:
            for item in panel.Source.Items:
                if item.Id and item.Text:
                    found[str(item.Text)] = (str(item.Id), bool(item.IsEnabled))
    return found


def state():
    """Button name -> enabled. Empty when the D5 plugin is not loaded in this Revit."""
    return dict((name, enabled) for name, (_, enabled) in _buttons().items())


def open_view(uidoc, name):
    """Make a 3D view the active view. Takes effect after the script returns."""
    for v in DB.FilteredElementCollector(uidoc.Document).OfClass(DB.View3D):
        if not v.IsTemplate and v.Name == name:
            uidoc.RequestViewChange(v)
            return True
    raise Exception("No 3D view named %s" % name)


def press(uiapp, name):
    """Post one D5 button. Returns what was done and the button states before it."""
    buttons = _buttons()
    if not buttons:
        raise Exception("The D5 Render tab is not loaded in this Revit")
    if name not in buttons:
        raise Exception("No D5 button named %s. Buttons: %s" % (name, ", ".join(sorted(buttons))))
    command_name, enabled = buttons[name]
    view = uiapp.ActiveUIDocument.Document.ActiveView
    out = {"button": name, "enabled": enabled, "posted": False,
           "active_view": str(view.ViewType), "before": state()}
    if not enabled:
        return out
    if view.ViewType != DB.ViewType.ThreeD:
        raise Exception("Open a 3D view first; D5 syncs the active 3D view")
    command = UI.RevitCommandId.LookupCommandId(command_name)
    if command is None or not uiapp.CanPostCommand(command):
        raise Exception("Revit cannot run %s right now" % name)
    uiapp.PostCommand(command)
    out["posted"] = True
    return out
