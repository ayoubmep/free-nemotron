# -*- coding: utf-8 -*-
"""Perspective camera views for D5 Render.

D5's "Sync Cameras" button turns Revit 3D camera views into D5 scenes, so the shots
are set up here, by code, and nobody has to place cameras by hand in D5.

    import d5_cameras
    result = d5_cameras.add_cameras(doc, d5_cameras.VILLA_SHOTS)

Positions are in metres: (eye x, y, z) and (target x, y, z). A re-run moves the
existing view with the same name instead of creating a duplicate.
"""
try:
    from pyrevit.api import DB, UI
except ImportError:      # any other bridge that runs Python inside Revit
    import clr
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    from Autodesk.Revit import DB, UI

M = 1.0 / 0.3048

# name, eye, target
VILLA_SHOTS = [
    (u"D5 Cam 01 - Garden", (-10.5, -17.0, 1.7), (7.0, 0.0, 3.4)),
    (u"D5 Cam 02 - Pool", (0.2, -9.2, 1.5), (10.0, 1.0, 3.3)),
    (u"D5 Cam 03 - Entrance", (24.0, -17.5, 1.7), (10.0, 0.0, 3.5)),
    (u"D5 Cam 04 - Aerial", (-14.0, -25.0, 16.0), (7.0, 0.0, 2.0)),
    (u"D5 Cam 05 - Lounge", (-4.6, -6.3, 1.25), (8.0, -1.5, 2.9)),
    (u"D5 Cam 06 - Dusk", (5.0, -8.9, 1.1), (7.5, 0.0, 2.7)),
]


def _orientation(eye, target, lift=0.0):
    e = DB.XYZ(eye[0] * M, eye[1] * M, (eye[2] + lift) * M)
    t = DB.XYZ(target[0] * M, target[1] * M, (target[2] + lift) * M)
    forward = (t - e).Normalize()
    right = forward.CrossProduct(DB.XYZ.BasisZ).Normalize()
    up = right.CrossProduct(forward).Normalize()
    return DB.ViewOrientation3D(e, up, forward)


def add_cameras(doc, shots, lift=0.0):
    """`lift` raises every eye and target, in metres, when the site is not at elevation 0."""
    view_type = None
    for vt in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
        if vt.ViewFamily == DB.ViewFamily.ThreeDimensional:
            view_type = vt
            break
    if view_type is None:
        raise Exception("No 3D view type in this project")

    existing = {}
    for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
        if not v.IsTemplate:
            existing[v.Name] = v

    out = []
    t = DB.Transaction(doc, "D5 camera views")
    t.Start()
    try:
        for name, eye, target in shots:
            view = existing.get(name)
            created = False
            if view is None or not view.IsPerspective:
                view = DB.View3D.CreatePerspective(doc, view_type.Id)
                view.Name = name
                created = True
            if view.IsLocked:
                view.Unlock()
            view.SetOrientation(_orientation(eye, target, lift))
            view.DetailLevel = DB.ViewDetailLevel.Fine
            view.DisplayStyle = DB.DisplayStyle.Shading
            out.append({"name": name, "id": view.Id.Value, "created": created})
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    return out
