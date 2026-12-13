# -*- coding: utf-8 -*-
"""Placeholder trees for D5.

An empty Revit template has no tree families, and D5's own trees are far better than
anything modelled here. So this module builds one simple Planting family (a trunk and
three rounded crowns) and places it where the trees should stand. In D5, replace the
placeholder with a tree from the D5 library; the positions come from Revit.

    import d5_trees
    result = d5_trees.place(doc, [(x, y), ...], level_name=u"Niveau 1")

Call it outside a transaction: loading a family opens its own.
"""
import math
import os
try:
    from pyrevit.api import DB, UI
except ImportError:      # any other bridge that runs Python inside Revit
    import clr
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    from Autodesk.Revit import DB, UI

M = 1.0 / 0.3048
FAMILY_NAME = u"D5 Arbre"
FOLIAGE = u"Demo - Feuillage"
TRUNK = u"Demo - Tronc"


class _LoadOptions(DB.IFamilyLoadOptions):
    def OnFamilyFound(self, familyInUse, overwriteParameterValues):
        overwriteParameterValues.Value = True
        return True

    def OnSharedFamilyFound(self, sharedFamily, familyInUse, source, overwriteParameterValues):
        overwriteParameterValues.Value = True
        return True


def _template(app):
    root = os.path.join(os.environ.get("ProgramData", "C:\\ProgramData"), "Autodesk",
                        "RVT " + app.VersionNumber, "Family Templates")
    for sub, name in (("English", "Metric Planting.rft"), ("English-Imperial", "Planting.rft")):
        path = os.path.join(root, sub, name)
        if os.path.exists(path):
            return path
    return None


def _find_family(doc):
    for f in DB.FilteredElementCollector(doc).OfClass(DB.Family):
        if f.Name == FAMILY_NAME:
            return f
    return None


def _build_family(doc):
    path = _template(doc.Application)
    if path is None:
        return None
    fam = doc.Application.NewFamilyDocument(path)
    try:
        t = DB.Transaction(fam, "Tree placeholder")
        t.Start()
        foliage = DB.Material.Create(fam, FOLIAGE)
        trunk = DB.Material.Create(fam, TRUNK)
        create = fam.FamilyCreate

        # trunk: a 0.36 m round post, 2.6 m tall
        ground = DB.SketchPlane.Create(fam, DB.Plane.CreateByNormalAndOrigin(DB.XYZ.BasisZ, DB.XYZ.Zero))
        r = 0.18 * M
        ring = DB.CurveArray()
        ring.Append(DB.Arc.Create(DB.XYZ.Zero, r, 0.0, math.pi, DB.XYZ.BasisX, DB.XYZ.BasisY))
        ring.Append(DB.Arc.Create(DB.XYZ.Zero, r, math.pi, 2 * math.pi, DB.XYZ.BasisX, DB.XYZ.BasisY))
        profile = DB.CurveArrArray()
        profile.Append(ring)
        post = create.NewExtrusion(True, profile, ground, 2.6 * M)
        post.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM).Set(trunk)

        # crown: three ellipsoids, each a half ellipse revolved around a vertical axis
        for cx, cy, cz, rx, rz in ((0.0, 0.0, 4.6, 2.1, 2.3), (1.1, 0.5, 3.7, 1.5, 1.4), (-1.0, -0.6, 3.9, 1.6, 1.5)):
            centre = DB.XYZ(cx * M, cy * M, cz * M)
            plane = DB.Plane.CreateByNormalAndOrigin(DB.XYZ.BasisY, DB.XYZ(cx * M, cy * M, 0.0))
            sketch = DB.SketchPlane.Create(fam, plane)
            bottom = DB.XYZ(cx * M, cy * M, (cz - rz) * M)
            top = DB.XYZ(cx * M, cy * M, (cz + rz) * M)
            half = DB.Ellipse.CreateCurve(centre, rx * M, rz * M, DB.XYZ.BasisX, DB.XYZ.BasisZ,
                                          -math.pi / 2, math.pi / 2)
            outline = DB.CurveArray()
            outline.Append(half)
            outline.Append(DB.Line.CreateBound(top, bottom))
            shape = DB.CurveArrArray()
            shape.Append(outline)
            crown = create.NewRevolution(True, shape, sketch, DB.Line.CreateBound(bottom, top), 0.0, 2 * math.pi)
            crown.get_Parameter(DB.BuiltInParameter.MATERIAL_ID_PARAM).Set(foliage)
        t.Commit()
        family = fam.LoadFamily(doc, _LoadOptions())
    finally:
        fam.Close(False)
    return family


def place(doc, spots, level_name, comment=u"demo:villa"):
    """Creates the family if needed and places one tree per (x, y) on the level."""
    family = _find_family(doc)
    created = False
    if family is None:
        family = _build_family(doc)
        created = True
        if family is None:
            return {"placed": 0, "reason": "no Planting family template on this PC"}

    level = None
    for l in DB.FilteredElementCollector(doc).OfClass(DB.Level):
        if l.Name == level_name:
            level = l
    if level is None:
        raise Exception(u"No level named %s" % level_name)

    t = DB.Transaction(doc, "Place placeholder trees")
    t.Start()
    try:
        if created:
            family.Name = FAMILY_NAME
        symbol = None
        for sid in family.GetFamilySymbolIds():
            symbol = doc.GetElement(sid)
            break
        if not symbol.IsActive:
            symbol.Activate()
            doc.Regenerate()
        placed = 0
        for i, (x, y) in enumerate(spots):
            point = DB.XYZ(x * M, y * M, level.Elevation)
            inst = doc.Create.NewFamilyInstance(point, symbol, level, DB.Structure.StructuralType.NonStructural)
            axis = DB.Line.CreateBound(point, point + DB.XYZ.BasisZ)
            DB.ElementTransformUtils.RotateElement(doc, inst.Id, axis, (i * 67 % 360) * math.pi / 180.0)
            p = inst.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
            if p and not p.IsReadOnly:
                p.Set(comment)
            placed += 1
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise
    return {"placed": placed, "family_created": created, "category": family.FamilyCategory.Name}
