"""Give a text-only model eyes: screenshot an app window (or take image files),
send them with reference photos to a free NVIDIA vision model, print its critique.

    python look.py --app revit --ref photo1.jpg --ref photo2.jpg
    python look.py --image model.png --ref photo.jpg --ask "Is the roof right?"
    python look.py --app blender --context "Render of the theatre, camera from the river"

The NVIDIA key is read from the NVIDIA_API_KEY environment variable. Never pass it
on the command line and never print it.
Only the Python standard library is used. Windows only (screenshots use PowerShell).
"""
import argparse
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

URL = "https://integrate.api.nvidia.com/v1/chat/completions"
MODELS_URL = "https://integrate.api.nvidia.com/v1/models"
# Tried in this order. The first id was not in Cherry Studio's model list in Dec 2026:
# run `look.py --list-models` to see which ones your key can use.
MODELS = [
    "nvidia/nemotron-3.5-super-vl-120b-a12b",
    "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning",
    "nvidia/nemotron-nano-12b-v2-vl",
    "google/gemma-3-12b-it",
]
TITLES = {"revit": "Autodesk Revit", "blender": "Blender", "autocad": "AutoCAD", "archicad": "Archicad",
          "sketchup": "SketchUp", "rhino": "Rhino"}

DEFAULT_ASK = """You are a senior architect checking a 3D model against reality.
{refs}The LAST image is our model, made by another AI that cannot see.
{context}
List the {n} most important differences between the model and the real building, most important first.
For each one give:
- WHAT is wrong, in one line
- the FIX in numbers that can be applied in code: heights and lengths in metres, angles in degrees,
  which end or side (north, south, river side, street side...), colours as RGB.
Silhouette and proportions first, then openings and glass, then materials, then the surroundings and the camera.
If the image is blank, cut off or unreadable, say only: IMAGE UNUSABLE, and why.
No praise, no code, only the list."""

PS_CAPTURE = r"""
param([string]$Title, [string]$Out)
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System; using System.Runtime.InteropServices; using System.Text;
public class W {
  public delegate bool EnumProc(IntPtr h, IntPtr l);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc f, IntPtr l);
  [DllImport("user32.dll")] public static extern int GetWindowText(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetProcessDPIAware();
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  public struct RECT { public int L, T, R, B; }
}
"@
[W]::SetProcessDPIAware() | Out-Null
$script:hit = [IntPtr]::Zero
[W]::EnumWindows({ param($h, $l)
  if ([W]::IsWindowVisible($h)) { $sb = New-Object Text.StringBuilder 512; [W]::GetWindowText($h, $sb, 512) | Out-Null
    if ($sb.ToString() -like "*$Title*") { $script:hit = $h; return $false } }
  return $true }, [IntPtr]::Zero) | Out-Null
if ($script:hit -eq [IntPtr]::Zero) { Write-Error "No visible window with '$Title' in its title"; exit 2 }
if ([W]::IsIconic($script:hit)) { [W]::ShowWindow($script:hit, 9) | Out-Null }
[W]::SetForegroundWindow($script:hit) | Out-Null
Start-Sleep -Milliseconds 700
$r = New-Object W+RECT; [W]::GetWindowRect($script:hit, [ref]$r) | Out-Null
$w = $r.R - $r.L; $h = $r.B - $r.T
$bmp = New-Object Drawing.Bitmap $w, $h
$g = [Drawing.Graphics]::FromImage($bmp); $g.CopyFromScreen($r.L, $r.T, 0, 0, $bmp.Size); $g.Dispose()
$bmp.Save($Out, [Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
"""

PS_SHRINK = r"""
param([string]$In, [string]$Out, [int]$Max)
Add-Type -AssemblyName System.Drawing
$src = [Drawing.Image]::FromFile($In)
$s = [Math]::Min(1.0, $Max / [Math]::Max($src.Width, $src.Height))
$w = [int]($src.Width * $s); $h = [int]($src.Height * $s)
$bmp = New-Object Drawing.Bitmap $w, $h
$g = [Drawing.Graphics]::FromImage($bmp); $g.InterpolationMode = 'HighQualityBicubic'
$g.DrawImage($src, 0, 0, $w, $h); $g.Dispose(); $src.Dispose()
$enc = [Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' }
$p = New-Object Drawing.Imaging.EncoderParameters 1
$p.Param[0] = New-Object Drawing.Imaging.EncoderParameter ([Drawing.Imaging.Encoder]::Quality), 82L
$bmp.Save($Out, $enc, $p); $bmp.Dispose()
"""


def ps(script, *args):
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8") as f:
        f.write(script)
        path = f.name
    try:
        exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0",
                           "powershell.exe")
        r = subprocess.run([exe if os.path.isfile(exe) else "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                            "-File", path, *args],
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit("Screenshot or resize failed: " + (r.stderr or r.stdout).strip()[:500])
    finally:
        os.unlink(path)


def as_jpeg_b64(path, max_side):
    out = tempfile.mktemp(suffix=".jpg")
    ps(PS_SHRINK, os.path.abspath(path), out, str(max_side))
    data = open(out, "rb").read()
    os.unlink(out)
    return base64.b64encode(data).decode("ascii"), len(data)


def get_key():
    """NVIDIA_API_KEY from this process, else from the user's saved environment (an app started
    before the key was saved does not see it in its own environment)."""
    key = os.environ.get("NVIDIA_API_KEY", "").strip()
    if not key and sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                key = str(winreg.QueryValueEx(k, "NVIDIA_API_KEY")[0]).strip()
        except OSError:
            key = ""
    return key


def list_models(key):
    req = urllib.request.Request(MODELS_URL, headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        ids = {m.get("id") for m in json.load(r).get("data", [])}
    for m in MODELS:
        print(("available  " if m in ids else "not listed ") + m)
    return ids


def call(model, content, key, max_tokens):
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}],
                       "max_tokens": max_tokens, "temperature": 0.2}).encode("utf-8")
    req = urllib.request.Request(URL, data=body, headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        msg = json.load(r)["choices"][0]["message"]
    text = (msg.get("content") or "").strip()
    if not text and msg.get("reasoning_content"):  # a reasoning model that ran out of tokens
        text = "(only the model's reasoning came back, raise --max-tokens)\n" + msg["reasoning_content"].strip()
    return text


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--app", help="window to screenshot: revit, blender, autocad... or any title text")
    a.add_argument("--image", action="append", default=[], help="image file(s) of the model, instead of --app")
    a.add_argument("--ref", action="append", default=[], help="reference photo(s) of the real thing")
    a.add_argument("--ask", help="your own question (default: architect critique with numeric fixes)")
    a.add_argument("--context", default="", help="what the model contains, sizes, camera... helps the critique")
    a.add_argument("-n", type=int, default=6, help="number of differences to list")
    a.add_argument("--model", help="vision model id (default: tries " + ", ".join(MODELS) + ")")
    a.add_argument("--save", default="", help="folder to keep the screenshot in (default: Pictures\\vision-check)")
    a.add_argument("--max-side", type=int, default=1280, help="images are shrunk to this size before sending")
    a.add_argument("--max-tokens", type=int, default=2500)
    a.add_argument("--dry-run", action="store_true", help="take the pictures, do not call the API")
    a.add_argument("--list-models", action="store_true", help="show which vision models your key can use")
    o = a.parse_args()

    if o.list_models:
        key = get_key()
        if not key:
            sys.exit("NVIDIA_API_KEY is not set. Run the cherry-architect installer again.")
        list_models(key)
        return

    shots = list(o.image)
    if o.app:
        folder = o.save or os.path.join(os.path.expanduser("~"), "Pictures", "vision-check")
        os.makedirs(folder, exist_ok=True)
        shot = os.path.join(folder, "%s_%s.png" % (o.app.split()[0].lower(), time.strftime("%Y%m%d_%H%M%S")))
        ps(PS_CAPTURE, TITLES.get(o.app.lower(), o.app), shot)
        print("screenshot:", shot)
        shots.append(shot)
    if not shots:
        sys.exit("Give --app or --image.")

    refs_txt = ""
    if o.ref:
        refs_txt = "The first %d image(s) show the real building. " % len(o.ref)
    ask = o.ask or DEFAULT_ASK.format(refs=refs_txt, n=o.n,
                                      context=("What the model contains: " + o.context) if o.context else "")
    content = [{"type": "text", "text": ask}]
    total = 0
    for p in o.ref + shots:
        b64, size = as_jpeg_b64(p, o.max_side)
        total += size
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}})
    print("images: %d, %d KB sent" % (len(o.ref) + len(shots), total // 1024))
    if o.dry_run:
        return

    key = get_key()
    if not key:
        sys.exit("NVIDIA_API_KEY is not set. Ask the user to run the cherry-architect installer again "
                 "(it saves the key). Never ask for the key in chat.")
    for model in ([o.model] if o.model else MODELS):
        try:
            text = call(model, content, key, o.max_tokens)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300].replace(key, "<key>")
            print("[%s] HTTP %s: %s" % (model, e.code, detail), file=sys.stderr)
            if e.code in (401, 403):
                sys.exit("NVIDIA refused the key (HTTP %s). Run the installer again with a fresh key." % e.code)
            if e.code == 429:
                time.sleep(20)
            continue
        except Exception as e:  # network, timeout
            print("[%s] %s" % (model, e), file=sys.stderr)
            continue
        if text:
            print("\n=== critique from %s ===\n%s" % (model, text))
            return
    sys.exit("No vision model answered. Try again in a minute, or pass --model with another id.")


if __name__ == "__main__":
    main()
