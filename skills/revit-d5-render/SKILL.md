---
name: revit-d5-render
description: Send the open Revit model to D5 Render with finished materials and ready-made camera scenes, from Claude, through pyRevit and the D5 Live Sync plugin. Use when the user asks to render a Revit model in D5, sync Revit to D5, set up D5 cameras or scenes from Revit, make Revit materials arrive ready in D5, or fix "D5 Sync" dialogs such as "Please update D5 Render" or "select installation folder".
---

# Revit to D5 Render

You prepare everything on the Revit side by code, then press the D5 plugin's own buttons by code. The user only picks a scene and clicks Render in D5.

| Step | Who | How |
|---|---|---|
| Model, levels, site | Claude | Revit API |
| Materials that arrive finished in D5 | Claude | `scripts/d5_materials.py` |
| Camera shots that arrive as D5 scenes | Claude | `scripts/d5_cameras.py` |
| Start D5, sync model, sync cameras | Claude | `scripts/d5_sync.py` |
| Sign in to D5, pick a scene, click Render | User | D5 has no scripting interface |

Do not take control of the screen for this. Everything above runs through the Revit API.

## Requirements

- Revit with pyRevit and a way for you to run Python in it (the pyRevit agent tools `run_query` / `run_modify`, or any bridge that gives a script `doc`, `uidoc` and `uiapp`).
- D5 Render and "D5 Live Sync for Revit" installed. The Revit ribbon must show a **D5 Render** tab.
- The Autodesk material library that ships with Revit (for the textures).

Pass the `scripts` folder of this skill as the `workspace` of each run, then `import` the modules.

## Never install D5 from inside Claude

On Windows the Claude desktop app is a packaged app. Anything a command started from a Claude session writes to `%APPDATA%` or to the user registry is redirected into Claude's private store (`%LOCALAPPDATA%\Packages\Claude_*\LocalCache\...`). From inside the session everything looks normal; no other program can see it.

If D5 is installed that way, the D5 Launcher keeps saying "Install", D5 Render will not start, and the Revit plugin cannot find D5. So:

- Tell the user to install D5 themselves: double-click the installer, or run it from a terminal opened from the Start menu.
- To inspect the real state of the PC, run the check inside Revit (`run_query`), which is outside Claude, not from the session's shell.

## Workflow

### 1. Check the plugin

```python
import d5_sync
result = d5_sync.state()
```

An empty result means the D5 tab is not loaded in this Revit version. A linked session shows `Stop D5: True` and `Sync Model: True`.

### 2. Materials

D5 converts each material's **appearance asset** (the Appearance tab), not its shading colour. It recognises Autodesk's standard asset types, including water, glazing, wood, concrete, ceramic and paint. So give every material a real appearance from the Autodesk library and nothing has to be re-assigned in D5.

```python
import d5_materials
result = d5_materials.apply(doc, {u"Pool water": u"Water-001", u"Lawn": u"Generic-021"})
```

- Use one Revit material per surface you may want to change later.
- Library asset names are internal ids (`Water-001`, `ACADGen-365`) and are the same in every Revit language. To choose one, list `app.GetAssets(DB.Visual.AssetType.Appearance)`, read each asset's `BaseSchema`, and read the file name of the connected `unifiedbitmap_Bitmap`; the file names are descriptive (`Sitework.Planting.Grass.Thick.png`).
- Ids that worked for the demo villa are in `d5_materials.VILLA`.

A mapping value can also be `(asset name, {property: value})` to adjust a private copy of the asset. Two uses that matter for renders:

- **Light-emitting surfaces.** A Generic asset with `generic_self_illum_luminance` set (the demo uses 2500 at 3000 K) arrives in D5 as an emissive material. Thin boxes with that material under a canopy, in a ceiling cove or under water give night shots without any light fixture family.
- **A colour the library lacks.** A paint asset with `wallpaint_color` set to near black makes dark frames.

### What the plugin carries from Revit, and what it does not

| Carried | How |
|---|---|
| Geometry of the active 3D view, and links | Start D5, Sync Model, Sync Links |
| Materials: colour, texture, roughness, metal, bump, opacity, glass, water, emissive | From the appearance asset |
| Perspective 3D views, as D5 scenes with position, direction and field of view | Sync Cameras |
| Revit light fixtures, as D5 point, spot, line and rectangular lights | Sync Lights |
| Decals | With the model |

Not carried: sun position and time, location, weather, render size and format, and anything from D5's own library (trees, people, cars, effects). Those are set in D5. Each D5 scene keeps its own environment, so the user sets the time of day once per scene.

### 3. Ground

D5 adds its own ground plane at elevation 0. It hides everything below it, so a sunken pool looks filled with grass. Either:

- build the site above 0 (the demo lifts everything 1.6 m and makes the lawn 240 m wide so its edge is out of sight), or
- tell the user to hide the "Terrain" object in D5's Object list, one click.

Do not model a "lawn" slab below elevation 0 and expect to see it.

### 4. Cameras

```python
import d5_cameras
result = d5_cameras.add_cameras(doc, [(u"D5 Cam 01 - Garden", (-9, -15, 1.7), (8, 1, 3))])
```

Each entry is a name, an eye point and a target point in metres. Check each view with a capture before syncing. A re-run moves the existing view with the same name.

### 4b. Trees

An empty template has no tree families, and D5's own trees are far better than modelled ones. `scripts/d5_trees.py` builds one simple Planting family and places it where trees should stand, so the layout is decided in Revit:

```python
import d5_trees
result = d5_trees.place(doc, [(-11, -6), (6, 12.6)], u"Niveau 1")
```

Call it outside a transaction. Tell the user to replace the placeholder with a D5 tree in D5. Do not present the placeholders as finished trees.

### 5. Start D5 and sync

Revit runs a posted command only after your script returns, so press **one button per run** and read the state in the next run.

```python
import d5_sync
d5_sync.open_view(uidoc, "My 3D view")        # run 1: D5 syncs the active 3D view
```
```python
result = d5_sync.press(uiapp, "Start D5")      # run 2
```
```python
result = d5_sync.state()                       # run 3, after D5 has loaded
```
```python
result = d5_sync.press(uiapp, "Sync Cameras")  # run 4
```

- Start D5 launches D5 Render and does the first model sync. Revit stays busy until D5 has loaded, which took over two minutes on a laptop. A `revit_busy` answer in that time is normal: wait and ask again, do not press the button twice.
- **Check that the link really came up.** D5 can open with an empty scene while Revit still shows `Start D5` enabled and `Stop D5` disabled: the launch worked but the link timed out. Press `Start D5` again; with D5 already open it links within seconds. Then press `Sync Model`.
- If D5 asks the user to sign in, they must do it; never type their password.
- After a model change press `Sync Model`. Materials the user changed in D5 are kept.
- `Stop D5` then `Start D5` gives a fresh D5 project.

### 6. Hand over

Tell the user: pick a scene in D5's Scene List, set the sun in the Environment panel, click the camera icon at the top right to render. Say plainly that you cannot see D5 and ask them to confirm what arrived.

## Demo villa

`scripts/villa_build.py` builds a two-storey villa in an empty project: stone wall, timber fins, balcony, pool, deck, pergola lounge, furniture, hedges, driveway and light strips, one material per surface. It expects the French default template (level "Niveau 1", wall type "Générique - 200 mm"); on another template, change the names in the file first. One modifying run does everything on the Revit side:

```python
import villa_build, d5_trees, d5_materials, d5_cameras
built = villa_build.build(doc)
trees = d5_trees.place(doc, villa_build.TREE_SPOTS, u"Niveau 1")
mats = d5_materials.apply(doc, d5_materials.VILLA)
cams = d5_cameras.add_cameras(doc, d5_cameras.VILLA_SHOTS, lift=villa_build.GROUND_LIFT)
result = {"build": built, "trees": trees, "materials": mats, "cameras": [c["name"] for c in cams]}
```

Keep that order: the tree family brings two materials that `d5_materials` then dresses.

Then follow step 5 with the view named `Demo D5`. A re-run replaces the previous villa.

## D5 Sync dialogs

| Dialog | Meaning | Fix |
|---|---|---|
| "Please install the latest version of D5 Render, or select installation folder" | The plugin found no `DisplayIcon` under `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\D5 Render` | Select Path, choose the folder that contains `d5_launcher.exe` |
| "Please update D5 Render, then try again!" | The plugin could not read D5's version from `%APPDATA%\D5Config\<md5 of the install path>\config.ini` | That folder is missing or D5 was moved; see "Never install D5 from inside Claude" |
| Nothing happens, Sync buttons stay grey | D5 has not finished loading, or is waiting at its sign-in screen | Wait, or ask the user to sign in |

## Before you say it is done

- [ ] `d5_sync.state()` shows `Stop D5` and `Sync Model` enabled.
- [ ] Every material you rely on has an appearance asset from the library (`d5_materials.apply` reported nothing missing).
- [ ] Nothing the user must see is below elevation 0, or they were told to hide Terrain.
- [ ] The user confirmed what they see in D5. You cannot check D5 yourself.
