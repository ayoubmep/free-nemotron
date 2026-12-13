# -*- coding: utf-8 -*-
"""Demo villa for D5 Render: house, pool, garden, furniture and night lighting.

    import villa_build
    result = villa_build.build(doc)

All dimensions are in metres; Revit works in feet. Everything created is tagged TAG in
Comments, so a re-run replaces the previous build. The script expects the French
default architectural template (level "Niveau 1", wall type "Générique - 200 mm").

Native walls, floors, doors and windows make the building. Thin parts that have no
family in an empty template (timber fins, pergola, furniture, hedges, light strips)
are simple DirectShape boxes, each with its own material.
"""
try:
    from pyrevit.api import DB, UI
except ImportError:      # any other bridge that runs Python inside Revit
    import clr
    clr.AddReference('RevitAPI')
    clr.AddReference('RevitAPIUI')
    from Autodesk.Revit import DB, UI
from System.Collections.Generic import List

M = 1.0 / 0.3048
TAG = u"demo:villa"

# D5 adds its own ground plane at elevation 0 and it hides anything below it, such as a
# sunken pool. The whole site is therefore built this far above 0, and the lawn is made
# wide enough that its edge is out of sight. Set to 0 if you prefer to hide D5's
# "Terrain" object by hand.
GROUND_LIFT = 1.6
LAWN_HALF_SIZE = 120.0

# Where the placeholder trees go (x, y). d5_trees.place() uses this list.
TREE_SPOTS = [(-11.0, -6.0), (-12.5, 3.0), (-9.0, 9.5), (-13.0, -12.0),
              (-2.0, 12.0), (6.0, 12.6), (13.0, 12.0), (22.5, 12.6)]

# name -> (shading colour). Appearances are assigned afterwards by d5_materials.
MATERIALS = {
    u"Demo - Enduit blanc": (240, 238, 232),
    u"Demo - Bardage bois": (150, 100, 60),
    u"Demo - Lames bois": (120, 78, 45),
    u"Demo - Beton": (170, 170, 170),
    u"Demo - Pierre": (190, 180, 160),
    u"Demo - Terrasse bois": (175, 130, 85),
    u"Demo - Eau": (70, 160, 200),
    u"Demo - Pelouse": (95, 150, 70),
    u"Demo - Carrelage piscine": (215, 230, 235),
    u"Demo - Paves": (150, 145, 140),
    u"Demo - Gravier": (185, 180, 170),
    u"Demo - Haie": (60, 110, 55),
    u"Demo - Parquet": (200, 165, 120),
    u"Demo - Tissu clair": (235, 230, 220),
    u"Demo - Marbre": (240, 240, 240),
    u"Demo - Metal sombre": (40, 40, 42),
    u"Demo - LED": (255, 236, 205),
    u"Demo - Feuillage": (70, 125, 60),
    u"Demo - Tronc": (95, 70, 50),
}


def P(x, y, z=0.0):
    return DB.XYZ(x * M, y * M, z * M)


def norm(name):
    return u" ".join(name.split())


def type_name(e):
    p = e.get_Parameter(DB.BuiltInParameter.SYMBOL_NAME_PARAM)
    return norm(p.AsString()) if p and p.AsString() else norm(e.Name)


def find(doc, cls, name):
    for e in DB.FilteredElementCollector(doc).OfClass(cls):
        if type_name(e) == name:
            return e
    return None


def need(doc, cls, name):
    e = find(doc, cls, name)
    if e is None:
        raise Exception(u"Missing %s: %s" % (cls.__name__, name))
    return e


def materials(doc, source=u"Peinture - Blanc"):
    existing = {}
    for m in DB.FilteredElementCollector(doc).OfClass(DB.Material):
        existing[m.Name] = m
    if source not in existing:
        raise Exception(u"Missing material: %s" % source)
    out = {}
    for name in sorted(MATERIALS):
        m = existing.get(name)
        if m is None:
            m = existing[source].Duplicate(name)
        rgb = MATERIALS[name]
        m.Color = DB.Color(rgb[0], rgb[1], rgb[2])
        out[name] = m
    return out


def layered_type(doc, cls, source, name, mat, width_m):
    t = find(doc, cls, name)
    if t is None:
        t = need(doc, cls, source).Duplicate(name)
    cs = t.GetCompoundStructure()
    idx = cs.GetFirstCoreLayerIndex()
    if idx < 0:
        idx = 0
    cs.SetLayerWidth(idx, width_m * M)
    cs.SetMaterialId(idx, mat.Id)
    t.SetCompoundStructure(cs)
    return t


def loop(points, z=0.0):
    cl = DB.CurveLoop()
    n = len(points)
    for i in range(n):
        a = points[i]
        b = points[(i + 1) % n]
        cl.Append(DB.Line.CreateBound(P(a[0], a[1], z), P(b[0], b[1], z)))
    return cl


def rect(x1, y1, x2, y2, clockwise=False):
    pts = [(x1, y1), (x2, y1), (x2, y2), (x1, y2)]
    if clockwise:
        pts.reverse()
    return pts


def tag(e):
    p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
    if p and not p.IsReadOnly:
        p.Set(TAG)
    return e


def floor(doc, outline, ftype, level, top_m, holes=None):
    loops = List[DB.CurveLoop]()
    loops.Add(loop(outline))
    for h in (holes or []):
        loops.Add(loop(h))
    f = DB.Floor.Create(doc, loops, ftype.Id, level.Id)
    f.get_Parameter(DB.BuiltInParameter.FLOOR_HEIGHTABOVELEVEL_PARAM).Set(top_m * M)
    return tag(f)


def wall(doc, a, b, wtype, level, height_m, base_m=0.0):
    line = DB.Line.CreateBound(P(a[0], a[1]), P(b[0], b[1]))
    w = DB.Wall.Create(doc, line, wtype.Id, level.Id, height_m * M, base_m * M, False, False)
    return tag(w)


def hosted(doc, symbol, host, level, x, y, sill_m=None):
    if not symbol.IsActive:
        symbol.Activate()
        doc.Regenerate()
    z = level.Elevation / M
    inst = doc.Create.NewFamilyInstance(P(x, y, z), symbol, host, level,
                                        DB.Structure.StructuralType.NonStructural)
    if sill_m is not None:
        p = inst.get_Parameter(DB.BuiltInParameter.INSTANCE_SILL_HEIGHT_PARAM)
        if p and not p.IsReadOnly:
            p.Set(sill_m * M)
    return tag(inst)


def symbol(doc, family, name, cat):
    for s in DB.FilteredElementCollector(doc).OfClass(DB.FamilySymbol).OfCategory(cat):
        if s.FamilyName == family and type_name(s) == name:
            return s
    raise Exception(u"Missing family type %s : %s" % (family, name))


def box(doc, mat, x1, y1, x2, y2, z1, z2, base=0.0):
    """A solid box as a DirectShape. z is measured from the ground floor (+ base)."""
    zb = GROUND_LIFT + base
    loops = List[DB.CurveLoop]()
    loops.Add(loop(rect(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)), zb + z1))
    options = DB.SolidOptions(mat.Id, DB.ElementId.InvalidElementId)
    solid = DB.GeometryCreationUtilities.CreateExtrusionGeometry(loops, DB.XYZ.BasisZ, (z2 - z1) * M, options)
    shape = DB.DirectShape.CreateElement(doc, DB.ElementId(DB.BuiltInCategory.OST_GenericModel))
    geometry = List[DB.GeometryObject]()
    geometry.Add(solid)
    shape.SetShape(geometry)
    return tag(shape)


def build(doc, coffee_table=True):
    """`coffee_table=False` leaves the living room table out, for a real one placed later."""
    out = {}
    t = DB.Transaction(doc, "Demo villa")
    t.Start()
    try:
        # --- clear the previous build
        stale = List[DB.ElementId]()
        for e in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
            p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
            if p and p.AsString() == TAG:
                stale.Add(e.Id)
        if stale.Count:
            doc.Delete(stale)
        out["deleted"] = stale.Count

        # --- levels: ground, first floor +3.30, roof +6.60, all lifted by GROUND_LIFT
        l1 = need(doc, DB.Level, u"Niveau 1")
        l2 = need(doc, DB.Level, u"Niveau 2")
        l3 = find(doc, DB.Level, u"Toiture")
        if l3 is None:
            l3 = DB.Level.Create(doc, (GROUND_LIFT + 6.6) * M)
            l3.Name = u"Toiture"
        l3.Elevation = (GROUND_LIFT + 6.6) * M
        l2.Elevation = (GROUND_LIFT + 3.3) * M
        l1.Elevation = GROUND_LIFT * M
        doc.Regenerate()

        # --- materials and types
        m = materials(doc)
        white = m[u"Demo - Enduit blanc"]
        fins = m[u"Demo - Lames bois"]
        conc = m[u"Demo - Beton"]
        dark = m[u"Demo - Metal sombre"]
        fabric = m[u"Demo - Tissu clair"]
        led = m[u"Demo - LED"]
        hedge = m[u"Demo - Haie"]

        gw = u"G\xe9n\xe9rique - 200 mm"
        gf = u"G\xe9n\xe9rique 150 mm"
        wt_white = layered_type(doc, DB.WallType, gw, u"Demo - Mur enduit blanc 300", white, 0.30)
        wt_wood = layered_type(doc, DB.WallType, gw, u"Demo - Mur bardage bois 250", m[u"Demo - Bardage bois"], 0.25)
        wt_stone = layered_type(doc, DB.WallType, gw, u"Demo - Mur pierre 400", m[u"Demo - Pierre"], 0.40)
        wt_inner = layered_type(doc, DB.WallType, gw, u"Demo - Cloison bois 120", fins, 0.12)
        wt_pool = layered_type(doc, DB.WallType, gw, u"Demo - Mur bassin 200", m[u"Demo - Carrelage piscine"], 0.20)
        ft_conc = layered_type(doc, DB.FloorType, gf, u"Demo - Dalle beton 300", conc, 0.30)
        ft_lawn = layered_type(doc, DB.FloorType, gf, u"Demo - Pelouse 300", m[u"Demo - Pelouse"], 0.30)
        ft_deck = layered_type(doc, DB.FloorType, gf, u"Demo - Terrasse bois 150", m[u"Demo - Terrasse bois"], 0.15)
        ft_water = layered_type(doc, DB.FloorType, gf, u"Demo - Eau 1300", m[u"Demo - Eau"], 1.30)
        ft_tile = layered_type(doc, DB.FloorType, gf, u"Demo - Fond bassin 200", m[u"Demo - Carrelage piscine"], 0.20)
        wt_glass = need(doc, DB.WallType, u"Vitrine")
        wt_rail = need(doc, DB.WallType, u"Vitrage ext\xe9rieur")
        doc.Regenerate()

        # ================================================================ SITE
        pool_out = (1.8, -7.2, 10.2, -2.8)   # outer face of the pool walls
        hole = rect(*pool_out, clockwise=True)
        house_hole = rect(0, 0, 14, 8, clockwise=True)   # the ground slab sits in it
        s = LAWN_HALF_SIZE
        floor(doc, rect(7 - s, -s, 7 + s, s), ft_lawn, l1, -0.15, [hole, house_hole])
        floor(doc, rect(-6.0, -9.5, 17.5, 0.0), ft_deck, l1, 0.0, [hole])
        floor(doc, rect(*pool_out), ft_tile, l1, -1.40)
        floor(doc, rect(2.0, -7.0, 10.0, -3.0), ft_water, l1, -0.10)
        pw = [(1.9, -7.1), (10.1, -7.1), (10.1, -2.9), (1.9, -2.9)]
        for i in range(4):
            wall(doc, pw[i], pw[(i + 1) % 4], wt_pool, l1, 1.40, -1.40)
        for x1, x2 in ((2.0, 2.03), (9.97, 10.0)):            # underwater pool lights
            for y in (-6.0, -4.0):
                box(doc, led, x1, y - 0.3, x2, y + 0.3, -0.75, -0.60)

        # driveway, gravel margin, stepping stones (all just above the lawn)
        box(doc, m[u"Demo - Paves"], 17.5, -16.0, 25.5, 10.0, -0.15, -0.03)
        box(doc, m[u"Demo - Gravier"], -1.4, 0.0, 0.0, 9.2, -0.15, -0.07)
        box(doc, m[u"Demo - Gravier"], 0.0, 8.0, 14.0, 9.2, -0.15, -0.07)
        for i in range(7):
            x = -7.3 - i * 1.15
            box(doc, conc, x, -5.45, x + 0.8, -4.55, -0.15, -0.08)

        # low planter with a hedge at the east end of the deck, screening the driveway
        box(doc, conc, 16.7, -9.5, 17.5, -3.2, 0.0, 0.45)
        box(doc, hedge, 16.75, -9.45, 17.45, -3.25, 0.45, 1.05)
        # boundary: stone wall with a hedge to the north, hedges west and east
        wall(doc, (-22.0, 15.0), (38.0, 15.0), wt_stone, l1, 2.55, -0.15)
        box(doc, hedge, -22.0, 13.9, 38.0, 14.7, -0.15, 1.7)
        box(doc, hedge, -16.6, -20.0, -15.8, 13.9, -0.15, 2.0)
        box(doc, hedge, 27.0, -20.0, 27.8, 13.9, -0.15, 2.0)

        # pergola lounge on the west deck
        px1, py1, px2, py2 = -5.6, -8.2, -1.6, -4.2
        for x, y in ((px1, py1), (px2 - 0.12, py1), (px1, py2 - 0.12), (px2 - 0.12, py2 - 0.12)):
            box(doc, dark, x, y, x + 0.12, y + 0.12, 0.0, 2.6)
        box(doc, dark, px1, py1, px2, py1 + 0.12, 2.6, 2.78)
        box(doc, dark, px1, py2 - 0.12, px2, py2, 2.6, 2.78)
        box(doc, dark, px1, py1, px1 + 0.12, py2, 2.6, 2.78)
        box(doc, dark, px2 - 0.12, py1, px2, py2, 2.6, 2.78)
        y = py1 + 0.25
        while y < py2 - 0.2:
            box(doc, fins, px1, y, px2, y + 0.06, 2.78, 2.9)
            y += 0.3
        box(doc, led, px1 + 0.2, py2 - 0.2, px2 - 0.2, py2 - 0.16, 2.55, 2.6)
        # outdoor sofa (L shape), cushions and low table
        box(doc, fins, -5.3, -7.9, -2.4, -7.0, 0.0, 0.3)
        box(doc, fabric, -5.25, -7.85, -2.45, -7.05, 0.3, 0.45)
        box(doc, fabric, -5.3, -7.9, -2.4, -7.7, 0.45, 0.8)
        box(doc, fins, -5.3, -7.0, -4.4, -4.9, 0.0, 0.3)
        box(doc, fabric, -5.25, -6.95, -4.45, -4.95, 0.3, 0.45)
        box(doc, fabric, -5.3, -7.0, -5.1, -4.9, 0.45, 0.8)
        box(doc, conc, -3.7, -6.4, -2.6, -5.5, 0.0, 0.32)
        # sun loungers south of the pool
        for x in (3.0, 4.3, 5.6):
            box(doc, fins, x, -9.3, x + 0.7, -7.5, 0.0, 0.22)
            box(doc, fabric, x + 0.03, -9.27, x + 0.67, -7.53, 0.22, 0.3)
            box(doc, fabric, x + 0.03, -9.27, x + 0.67, -8.9, 0.3, 0.42)

        # ================================================================ GROUND FLOOR
        floor(doc, rect(0, 0, 14, 8), ft_conc, l1, 0.0)
        g = {}
        g["w"] = wall(doc, (0.15, 7.85), (0.15, 0.15), wt_white, l1, 3.0)
        g["s1"] = wall(doc, (0.15, 0.15), (1.0, 0.15), wt_white, l1, 3.0)
        g["glass"] = wall(doc, (1.0, 0.15), (9.0, 0.15), wt_glass, l1, 3.0)
        g["s2"] = wall(doc, (9.0, 0.15), (13.85, 0.15), wt_white, l1, 3.0)
        g["e"] = wall(doc, (13.85, 0.15), (13.85, 7.85), wt_white, l1, 3.0)
        g["n"] = wall(doc, (13.85, 7.85), (0.15, 7.85), wt_white, l1, 3.0)
        # tall stone wall on the east side: carries the upper block, rises above the roof
        wall(doc, (16.2, -2.6), (16.2, 2.2), wt_stone, l1, 7.65, -0.15)
        box(doc, m[u"Demo - Paves"], 14.0, 0.0, 16.0, 8.0, -0.15, -0.03)   # covered passage
        # timber fins either side of the entrance door
        for x0, count in ((9.3, 7), (12.2, 7)):
            for i in range(count):
                x = x0 + i * 0.25
                box(doc, fins, x, -0.30, x + 0.05, -0.02, 0.0, 3.0)
        # interior: oak floor, timber feature wall, sofa, tables
        box(doc, m[u"Demo - Parquet"], 0.3, 0.3, 13.7, 7.7, 0.0, 0.02)
        wall(doc, (0.3, 4.4), (9.0, 4.4), wt_inner, l1, 3.0)
        box(doc, fabric, 2.0, 2.6, 5.4, 3.6, 0.05, 0.45)
        box(doc, fabric, 2.0, 3.4, 5.4, 3.6, 0.45, 0.85)
        if coffee_table:
            box(doc, m[u"Demo - Marbre"], 3.1, 1.3, 4.3, 1.9, 0.05, 0.35)
        box(doc, fins, 6.3, 2.0, 8.5, 3.0, 0.72, 0.77)
        box(doc, dark, 6.5, 2.2, 6.58, 2.8, 0.02, 0.72)
        box(doc, dark, 8.22, 2.2, 8.3, 2.8, 0.02, 0.72)
        box(doc, led, 6.6, 2.46, 8.2, 2.54, 2.1, 2.14)          # pendant over the table
        box(doc, led, 1.2, 0.5, 8.8, 0.56, 2.94, 2.98)          # ceiling coves
        box(doc, led, 1.2, 4.2, 8.8, 4.26, 2.94, 2.98)
        box(doc, led, 1.0, -1.0, 13.8, -0.94, 2.96, 3.0)        # strip under the canopy

        # ================================================================ FIRST FLOOR
        slab = [(-0.4, -1.2), (6.0, -1.2), (6.0, -2.6), (16.0, -2.6), (16.0, 6.0),
                (14.4, 6.0), (14.4, 8.4), (-0.4, 8.4)]
        floor(doc, slab, ft_conc, l2, 0.0)
        u = {}
        u["w"] = wall(doc, (6.125, 5.875), (6.125, -1.875), wt_wood, l2, 3.0)
        u["s1"] = wall(doc, (6.125, -1.875), (6.6, -1.875), wt_wood, l2, 3.0)
        u["glass"] = wall(doc, (6.6, -1.875), (15.4, -1.875), wt_glass, l2, 3.0)
        u["s2"] = wall(doc, (15.4, -1.875), (15.875, -1.875), wt_wood, l2, 3.0)
        u["e"] = wall(doc, (15.875, -1.875), (15.875, 5.875), wt_wood, l2, 3.0)
        u["n"] = wall(doc, (15.875, 5.875), (6.125, 5.875), wt_wood, l2, 3.0)
        floor(doc, rect(5.7, -2.9, 16.0, 6.3), ft_conc, l3, 0.0)
        # white frame around the glazing, balcony with a glass balustrade
        box(doc, white, 6.0, -2.6, 6.3, -2.0, 0.0, 3.0, 3.3)
        box(doc, white, 15.7, -2.6, 16.0, -2.0, 0.0, 3.0, 3.3)
        wall(doc, (6.3, -2.5), (15.7, -2.5), wt_rail, l2, 1.05)
        # timber fins on the west face, above the lower roof
        for i in range(19):
            y = -1.6 + i * 0.4
            box(doc, fins, 5.70, y, 5.98, y + 0.05, 0.0, 3.0, 3.3)
        # interior: oak floor, partition, bed, light strip
        box(doc, m[u"Demo - Parquet"], 6.25, -1.75, 15.75, 5.75, 0.0, 0.02, 3.3)
        wall(doc, (6.25, 2.6), (15.75, 2.6), wt_inner, l2, 3.0)
        box(doc, fins, 9.4, -0.6, 11.4, 1.6, 0.03, 0.33, 3.3)
        box(doc, fabric, 9.45, -0.55, 11.35, 1.55, 0.33, 0.55, 3.3)
        box(doc, fins, 9.3, 1.6, 11.5, 1.68, 0.03, 1.1, 3.3)
        box(doc, led, 7.0, -1.6, 15.0, -1.54, 2.94, 2.98, 3.3)
        box(doc, led, 7.0, 2.4, 15.0, 2.46, 2.94, 2.98, 3.3)
        doc.Regenerate()

        # ================================================================ OPENINGS
        win_tall = symbol(doc, u"Fixe", u"0915 x 1830mm", DB.BuiltInCategory.OST_Windows)
        win_mid = symbol(doc, u"Fixe", u"0915 x 1220mm", DB.BuiltInCategory.OST_Windows)
        door = symbol(doc, u"Simple avec alignement", u"0915 x 2134mm", DB.BuiltInCategory.OST_Doors)
        hosted(doc, door, g["s2"], l1, 11.5, 0.15)
        for y in (2.5, 5.5):
            hosted(doc, win_tall, g["w"], l1, 0.15, y, 0.6)
        for x in (3.0, 7.0, 11.0):
            hosted(doc, win_mid, g["n"], l1, x, 7.85, 1.0)
        for x in (8.5, 11.0, 13.5):
            hosted(doc, win_mid, u["n"], l2, x, 5.875, 1.0)
        for y in (3.5, 4.9):
            hosted(doc, win_tall, u["e"], l2, 15.875, y, 0.5)

        # --- a 3D view for D5 to sync from
        view = None
        for v in DB.FilteredElementCollector(doc).OfClass(DB.View3D):
            if not v.IsTemplate and v.Name == u"Demo D5":
                view = v
        if view is None:
            vft = None
            for vt in DB.FilteredElementCollector(doc).OfClass(DB.ViewFamilyType):
                if vt.ViewFamily == DB.ViewFamily.ThreeDimensional:
                    vft = vt
                    break
            view = DB.View3D.CreateIsometric(doc, vft.Id)
            view.Name = u"Demo D5"
        view.DetailLevel = DB.ViewDetailLevel.Fine
        view.DisplayStyle = DB.DisplayStyle.Shading
        out["view_id"] = view.Id.Value
        t.Commit()
    except Exception:
        if t.HasStarted() and not t.HasEnded():
            t.RollBack()
        raise

    count = 0
    for e in DB.FilteredElementCollector(doc).WhereElementIsNotElementType():
        p = e.get_Parameter(DB.BuiltInParameter.ALL_MODEL_INSTANCE_COMMENTS)
        if p and p.AsString() == TAG:
            count += 1
    out["tagged_elements"] = count
    return out
