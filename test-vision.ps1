<#
.SYNOPSIS
  Checks the vision half of cherry-architect with your saved NVIDIA key.

.DESCRIPTION
  1. Lists which of vision-check's vision models your key can use.
  2. Draws a test picture (a red square and a blue circle on white) in your temp folder.
  3. Sends it to the vision model through vision-check's look.py and checks the answer names both shapes.
  Uses the NVIDIA_API_KEY saved by install.ps1. The key is never shown.
  -DryRun draws and shrinks the picture without calling NVIDIA.
#>
[CmdletBinding()]
param([switch]$DryRun, [string]$Python = "", [string]$Model = "")

$ErrorActionPreference = "Stop"
$Look = Join-Path $PSScriptRoot "skills\vision-check\look.py"

function Run-Look([string[]]$LookArgs) {
    $ErrorActionPreference = "Continue"   # look.py writes model errors to stderr; keep them as text
    if ($Python) { $out = & $Python $Look @LookArgs 2>&1 }
    else {
        $uv = Get-Command uv -ErrorAction SilentlyContinue
        $uvPath = if ($uv) { $uv.Source } elseif (Test-Path "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe") { "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe" } else { $null }
        if ($uvPath) { $out = & $uvPath run --no-project --quiet --python 3.12 $Look @LookArgs 2>&1 }
        else { $out = & python $Look @LookArgs 2>&1 }
    }
    $script:LookExit = $LASTEXITCODE
    return ($out | Out-String)
}

$img = Join-Path $env:TEMP "cherry-architect-vision-test.png"
Add-Type -AssemblyName System.Drawing
$bmp = New-Object Drawing.Bitmap 640, 400
$g = [Drawing.Graphics]::FromImage($bmp)
$g.Clear([Drawing.Color]::White)
$g.FillRectangle([Drawing.Brushes]::Red, 60, 100, 200, 200)
$g.FillEllipse([Drawing.Brushes]::Blue, 360, 100, 200, 200)
$g.Dispose(); $bmp.Save($img, [Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
Write-Host "test picture: $img"

if ($DryRun) {
    $text = Run-Look @("--image", $img, "--dry-run")
    Write-Host $text
    if ($script:LookExit -eq 0 -and $text -match "images: 1") { Write-Host "DRY RUN OK: picture made and shrunk, NVIDIA not called." -ForegroundColor Green; exit 0 }
    Write-Host "DRY RUN FAILED" -ForegroundColor Red; exit 1
}

$k = [Environment]::GetEnvironmentVariable("NVIDIA_API_KEY", "User")
if (-not $k -and -not $env:NVIDIA_API_KEY) { Write-Host "NVIDIA_API_KEY is not saved. Run install.ps1 first." -ForegroundColor Red; exit 1 }
Remove-Variable k

Write-Host ""; Write-Host "Vision models your key can use:" -ForegroundColor Yellow
Write-Host (Run-Look @("--list-models"))

Write-Host "Asking the vision model about the test picture..." -ForegroundColor Yellow
$lookArgs = @("--image", $img, "--max-tokens", "800", "--ask",
    "List every shape in this image with its colour, one per line, like: red square. Nothing else.")
if ($Model) { $lookArgs += @("--model", $Model) }
$text = Run-Look $lookArgs
Write-Host $text
$sawSquare = $text -match "(?i)red[^\n]{0,20}(square|rectangle)|(square|rectangle)[^\n]{0,20}red"
$sawCircle = $text -match "(?i)blue[^\n]{0,20}(circle|ellipse|disc|round)|(circle|ellipse|disc)[^\n]{0,20}blue"
if ($script:LookExit -eq 0 -and $sawSquare -and $sawCircle) {
    Write-Host "PASS: the vision model saw the red square and the blue circle." -ForegroundColor Green; exit 0
}
Write-Host "FAIL: the answer did not name both shapes (see above). Try -Model with an id marked 'available'." -ForegroundColor Red
exit 1
