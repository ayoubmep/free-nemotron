# free-nemotron

A free AI architect assistant on your PC (installer name: cherry-architect): **Cherry Studio** + **NVIDIA Nemotron 3 Ultra** + **OmniBridge**.
It builds in Revit and Blender, uses ready-made CAD skills, and checks its own work with a vision model
before it tells you it is done.

You give it one thing: your NVIDIA API key. The installer does the rest.

Windows 10/11. macOS later.

## What you get

- **Nemotron 3 Ultra** (NVIDIA, 1M-token context) as the default model in Cherry Studio.
- **OmniBridge**, a free MCP server that lets the model run scripts inside Revit, Blender, AutoCAD,
  Archicad, Rhino, SketchUp and more.
- **8 skills**: real sites from map data, structure, architecture, materials and render views, BIM
  objects, D5 Render, pyRevit buttons, and **vision-check**.
- An **Architect** assistant whose instructions say: use OmniBridge, use the skills, run vision-check
  before saying "done", and report only counts it has checked.

## Install

1. Install [Cherry Studio](https://cherry-ai.com) (2.2 or newer). Open it once, then close it.
2. Get a free NVIDIA key: go to [build.nvidia.com](https://build.nvidia.com), sign in, open any model,
   click **Get API Key**. It starts with `nvapi-`. The free tier is rate-limited and meant for trying things out.
3. Download this repository (green **Code** button > **Download ZIP**) and unzip it.
4. In the unzipped folder, right-click empty space > **Open in Terminal**, and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

5. Paste your key when it asks (it stays hidden). In Cherry Studio, click **OK** on the NVIDIA window,
   then **Install** on the OmniBridge window and switch OmniBridge on.
6. Import the assistant: Cherry Studio > Library > Assistants > **Import Assistant** >
   `presets\architect-assistant.json`. Pick **Nemotron 3 Ultra 550B A55B** and attach **omnibridge**.
7. Restart Cherry Studio.

**Fully automatic option.** Close Cherry Studio and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -Direct
```

This writes the settings straight into Cherry's database: key, models, default model, OmniBridge switched
on, and the Architect assistant with OmniBridge attached, so steps 5 and 6 are not needed. It backs the
database up first and stops without changing anything if your Cherry version stores settings differently.
Made for Cherry Studio 2.2.x.

**See first, change nothing:**

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 -DryRun
```

## Check that the vision model works

```powershell
powershell -ExecutionPolicy Bypass -File .\test-vision.ps1
```

It lists the vision models your key can use, draws a red square and a blue circle, and asks the vision model
what it sees. PASS means the eyes work.

## How the two models work together

Nemotron 3 Ultra reads and writes text only. It cannot see what it built. The `vision-check` skill gives it eyes:

```
Nemotron 3 Ultra  --OmniBridge-->  Revit / Blender      (build)
       ^                                |
       |                          screenshot of the window
       |                                v
       +---- numbered fixes ----  NVIDIA vision model     (look)
```

1. Nemotron builds or changes the model through OmniBridge.
2. vision-check takes a screenshot of the app and sends it, with your reference photos, to a free NVIDIA
   vision model.
3. The vision model sends back a numbered list of fixes with real numbers (metres, degrees, RGB).
4. Nemotron applies them and looks again, up to 3 rounds.

## Try it

In Cherry Studio, open **Architect** and ask:

- "Which CAD apps are connected?"
- "Model the site around the Grand Theatre of Rabat in Revit from map data, then show me the 3D view."
- "Build a two-storey villa, 12 x 9 m, flat roof, big windows on the south side. Check it with vision-check
  before you tell me it's done."

## Where your key goes

- Your Windows user environment variable `NVIDIA_API_KEY`, so vision-check can use it.
- Cherry Studio's NVIDIA provider. Cherry stores provider keys **in plain text** in its database
  (`%APPDATA%\CherryStudio\Data\cherrystudio.sqlite`). This is how Cherry works.
- Nowhere else. The installer never prints it, never writes it to a file, and never sends it anywhere but
  NVIDIA (one tiny test request) and Cherry.
- With the default (non-`-Direct`) install, the key goes to Cherry inside a `cherrystudio://` link, so it is
  briefly on the command line of the Cherry process that receives the link.

## Install options

| Option | What it does |
|---|---|
| `-DryRun` | Shows every step, changes nothing. With `-Direct`, it tries the settings on a temporary copy of Cherry's database, checks the copy, then deletes it. |
| `-Direct` | Writes Cherry's settings directly (Cherry must be closed, backup first). |
| `-SkipOmniBridge` | Does not install OmniBridge. |
| `-SkipSkills` | Does not copy the skills. |
| `-SkipKeyCheck` | Does not send the test request to NVIDIA. |
| `-OmniBridgeApps revit` | Installs the OmniBridge add-in only into these apps (default: `all` found on the PC). |
| `-Python C:\path\python.exe` | Uses this Python instead of the one uv downloads. |

## Remove

- Skills: `python installer\cherry_setup.py remove-skills`
- Key: `[Environment]::SetEnvironmentVariable("NVIDIA_API_KEY", $null, "User")`, then remove it in
  Cherry > Settings > Providers > NVIDIA.
- OmniBridge: `omnibridge uninstall all`, then `uv tool uninstall omnibridge-mcp`.
- Old skill folders replaced by the installer are in `%LOCALAPPDATA%\cherry-architect\backups`.

## Troubleshooting

- **"Cherry Studio has not been opened yet"**: open Cherry once, close it, run again.
- **Key check fails with 401**: copy the key again from build.nvidia.com.
- **OmniBridge does not show tools**: Cherry > Settings > MCP > switch omnibridge on. Run `omnibridge apps`
  to see which CAD apps are reachable; the CAD app must be open.
- **vision-check says the key is missing**: restart Cherry Studio after installing.
- **vision-check: no model answered**: run `test-vision.ps1` and pass `-Model` with an id marked `available`.

## For developers

```powershell
python -m unittest discover -s tests -v
```

The tests run offline. They check the deep links against Cherry's own parsing rules, the skill copy,
and the `-Direct` database changes on a database built from Cherry 2.2.8's schema.
How Cherry stores its settings, and why the installer does what it does:
[docs/HOW-CHERRY-STORES-CONFIG.md](docs/HOW-CHERRY-STORES-CONFIG.md).

## Credits and licenses

- This repository: MIT, see [LICENSE](LICENSE).
- [OmniBridge](https://github.com/ayoubmep/omnibridge-mcp): MIT, installed from its own repository.
- Cherry Studio and NVIDIA's models are separate products with their own terms.
- Map data used by the site skills: (c) OpenStreetMap contributors (ODbL). Terrain tiles: Mapzen / AWS Open Data.
