# free-nemotron

A free AI architect assistant on your PC: **Cherry Studio** + **NVIDIA Nemotron 3 Ultra** + **OmniBridge**.
It builds in Revit and Blender, uses ready-made CAD skills, and checks its own work with a vision model
before it tells you it is done.

One command, one key, then you chat:

1. Run the command below.
2. Paste your NVIDIA key.
3. Chat.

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

1. Open **PowerShell** (Start menu > type `PowerShell` > Enter; a normal window, not "as Administrator")
   and run this command:

```powershell
irm https://raw.githubusercontent.com/ayoubmep/free-nemotron/v0.2.0/get.ps1 | iex
```

2. **Paste your key** when it asks (it stays hidden). No key yet? Go to
   [build.nvidia.com](https://build.nvidia.com), sign in, open any model, click **Get API Key**. It starts
   with `nvapi-`. The free tier is rate-limited and meant for trying things out.
3. **Chat.** Cherry Studio opens on the **Architect** chat. Type what you want to build.

That's it. The installer installs Cherry Studio if you don't have it (from winget, or from Cherry's
official GitHub release with its checksum checked), plus uv, OmniBridge and the skills, and sets Cherry up:
your key, Nemotron 3 Ultra as the default model, OmniBridge switched on, the Architect assistant and its
first chat. The first time, Cherry shows its privacy notice: read it and accept it, the chat is behind it.

The command downloads the tagged release `v0.2.0` (not the changing main branch) to
`%LOCALAPPDATA%\free-nemotron\v0.2.0` and runs its `install.ps1`. Read
[get.ps1](get.ps1) and [install.ps1](install.ps1) first if you like.

**Already have Cherry Studio?** Same command. Close Cherry when the installer asks. It backs up Cherry's
database first and only adds things: your chats, assistants and other keys stay. Made for Cherry Studio
2.2.x; if your Cherry stores its settings differently, the installer changes nothing in the database and
uses Cherry's own import windows instead (you click OK twice and import the assistant yourself).

**From a download instead of the one-liner:** green **Code** button > **Download ZIP**, unzip, right-click
the folder > **Open in Terminal**, and run:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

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
- Only when the installer falls back to Cherry's import windows (`-UseLinks`, or a Cherry version it does
  not know), the key goes to Cherry inside a `cherrystudio://` link, so it is briefly on the command line of
  the Cherry process that receives the link.

## Install options

| Option | What it does |
|---|---|
| `-DryRun` | Shows every step, installs and changes nothing. It tries the Cherry settings on a temporary copy of Cherry's database, checks the copy, then deletes it. |
| `-UseLinks` | Does not write Cherry's database; uses Cherry's own import windows (you click OK, import the assistant yourself). |
| `-Direct` | Writes Cherry's database and stops if that is not possible (no fall-back to the import windows). |
| `-NoOpen` | Does not open Cherry Studio at the end. |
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
- Cherry Studio itself: Windows Settings > Apps > Cherry Studio > Uninstall. The downloaded installer
  files are in `%LOCALAPPDATA%\free-nemotron`.

## Troubleshooting

- **Cherry did not finish its first start**: open Cherry once yourself, close it (tray icon > Quit), run
  the command again.
- **Key check fails**: the installer asks for the key again (3 tries). Copy it fresh from build.nvidia.com.
- **Undo Cherry's settings**: close Cherry, copy the backup from `%LOCALAPPDATA%\cherry-architect\backups\<date>\cherrystudio.sqlite`
  over `%APPDATA%\CherryStudio\Data\cherrystudio.sqlite` (delete the `-wal` and `-shm` files next to it first).
- **OmniBridge does not show tools**: Cherry > Settings > MCP > switch omnibridge on. Run `omnibridge apps`
  to see which CAD apps are reachable; the CAD app must be open.
- **vision-check says the key is missing**: restart Cherry Studio after installing.
- **vision-check: no model answered**: run `test-vision.ps1` and pass `-Model` with an id marked `available`.

## For developers

```powershell
python -m unittest discover -s tests -v
```

The tests run offline. They check the deep links against Cherry's own parsing rules, the skill copy,
and the database changes (provider, models, OmniBridge, Architect assistant and chat, setup wizard) on a
database built from Cherry 2.2.8's schema.
How Cherry stores its settings, and why the installer does what it does:
[docs/HOW-CHERRY-STORES-CONFIG.md](docs/HOW-CHERRY-STORES-CONFIG.md).

## Credits and licenses

- This repository: MIT, see [LICENSE](LICENSE).
- [OmniBridge](https://github.com/ayoubmep/omnibridge-mcp): MIT, installed from its own repository.
- Cherry Studio and NVIDIA's models are separate products with their own terms.
- Map data used by the site skills: (c) OpenStreetMap contributors (ODbL). Terrain tiles: Mapzen / AWS Open Data.
