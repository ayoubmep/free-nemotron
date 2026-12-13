---
name: vision-check
description: Give yourself eyes. Use this whenever you build or change something visual in Revit, Blender, AutoCAD, Archicad or another CAD app and you cannot see images yourself - after each modelling step, before you say a model or render is finished, and whenever the user gives you reference photos. It screenshots the app window and asks a free NVIDIA vision model to compare it with the reference photos, and returns a numbered list of fixes with numbers you can apply in code.
---

# vision-check

You cannot see images. This skill sends a screenshot of the app to a vision model and gives you its
critique as text. Use it as a loop: build, look, fix, look again.

## Run it

```
"<this skill folder>\look.cmd" --app revit --ref "D:\path\photo1.jpg" --ref "D:\path\photo2.jpg" --context "Theatre shell 209 x 153 x 30 m, head at the north-west, camera from the river"
```

- `--app revit` (or blender, autocad, archicad, sketchup, rhino) screenshots that window. Make the view
  show what you want checked first: open the right 3D view, zoom so the subject fills about a third of it.
- `--image file.png` checks an image file instead (a render, an export).
- `--ref` reference photos of the real building. Up to 3. Without them it can only judge the look.
- `--context` the facts you know: sizes, what each element is, where the camera is. Better facts give
  better numbers.
- `--ask "..."` your own question instead of the default critique.
- `--dry-run` takes and shrinks the pictures without calling the API, to test.
- `--list-models` shows which vision models the key can use.

`look.cmd` runs `look.py` with uv's Python, or with `python` if uv is missing. You can also run
`python look.py ...` directly. Screenshots are kept in `Pictures\vision-check`.

The script uses the NVIDIA_API_KEY environment variable (saved by the cherry-architect installer).
Never ask the user for the key in chat, never print it, never write it in a file. If it is missing,
tell the user to run the installer again.

## The loop

1. Build or change the model.
2. Run look.py. Read the list.
3. If it says IMAGE UNUSABLE, fix the view (open the 3D view, zoom to fit, Realistic style) and run it again.
4. Apply the fixes from the top of the list. Use its numbers, but sanity-check them against the facts you
   have: the vision model can misjudge scale from a photo.
5. Run look.py again. Stop after 3 rounds, or when only small details are left.
6. Tell the user which fixes you applied, with the numbers, and give the screenshot paths
   (they are printed as `screenshot: ...`) so the user can see the before and after.

## Honest reporting

Report only what the critique and your reads show. Never say a picture was saved or a model is finished
without checking: open the file size, read the element counts.
