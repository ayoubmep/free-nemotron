<#
.SYNOPSIS
  Turns Cherry Studio into a free AI architect assistant: NVIDIA Nemotron 3 Ultra + OmniBridge + CAD skills.

.DESCRIPTION
  You paste your NVIDIA API key once. The installer:
    1. saves the key for your Windows user (NVIDIA_API_KEY) and checks it with NVIDIA
    2. installs uv and OmniBridge (the free MCP server for Revit, Blender and 26 more CAD apps)
    3. copies the skills (vision-check + Revit skills) into Cherry Studio
    4. adds the key to Cherry's NVIDIA provider and registers OmniBridge as an MCP server
    5. sets up the "Architect" assistant

  Run it from a normal PowerShell window (not from inside another app).

.PARAMETER DryRun
  Shows every step without changing anything. With -Direct it applies the settings to a copy of
  Cherry's database and checks the copy.

.PARAMETER Direct
  Writes the settings straight into Cherry Studio's database (Cherry must be closed; a backup is made
  first). Fully automatic: also sets the default model and creates the Architect assistant with
  OmniBridge attached. Made for Cherry Studio 2.2.x; it stops without changing anything if the
  database looks different. Without -Direct the installer uses Cherry's own import links, and you
  click OK twice in Cherry.

.PARAMETER UpdateOmniBridge
  Reinstall OmniBridge even if it is already installed (close apps that use it first).

.PARAMETER Python
  Use this Python (3.9+) for the helper scripts instead of uv's Python.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\install.ps1 -DryRun
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [switch]$Direct,
    [switch]$SkipOmniBridge,
    [switch]$UpdateOmniBridge,
    [switch]$SkipSkills,
    [switch]$SkipKeyCheck,
    [string]$OmniBridgeSource = "https://github.com/ayoubmep/omnibridge-mcp/archive/refs/heads/main.zip",
    [string]$OmniBridgeApps = "all",
    [string]$CherryData = "",
    [string]$CherryInstall = "",
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$Repo = $PSScriptRoot
$Helper = Join-Path $Repo "installer\cherry_setup.py"
if (-not $CherryData) { $CherryData = Join-Path $env:APPDATA "CherryStudio\Data" }
if (-not $CherryInstall) { $CherryInstall = Join-Path $env:LOCALAPPDATA "Programs\Cherry Studio" }
$CherryExe = Join-Path $CherryInstall "Cherry Studio.exe"
$Tag = ""
if ($DryRun) { $Tag = "[dry-run] " }

function Say($text) { Write-Host $text }
function Step($n, $text) { Write-Host ""; Write-Host ("[{0}/6] {1}" -f $n, $text) -ForegroundColor Yellow }
function Fail($text) { Write-Host ""; Write-Host $text -ForegroundColor Red; exit 1 }
function Pause-Enter($text) { if (-not $DryRun) { [void](Read-Host $text) } else { Say "$Tag(would wait: $text)" } }

function Update-PathFromRegistry {
    $m = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $u = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$m;$u;$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Microsoft\WinGet\Links"
}

function Find-Uv {
    $c = Get-Command uv -ErrorAction SilentlyContinue
    if ($c) { return $c.Source }
    foreach ($p in @("$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe", "$env:USERPROFILE\.local\bin\uv.exe")) {
        if (Test-Path $p) { return $p }
    }
    return $null
}

function Find-Python {
    # A real Python, not the Microsoft Store shortcut.
    foreach ($name in @("python", "py")) {
        $c = Get-Command $name -ErrorAction SilentlyContinue
        if ($c -and $c.Source -notlike "*WindowsApps*") { return $c.Source }
    }
    return $null
}

$script:Uv = $null
function Invoke-Helper {
    param([string[]]$HelperArgs)
    if ($Python) {
        & $Python $Helper @HelperArgs
    } elseif ($script:Uv) {
        & $script:Uv run --no-project --quiet --python 3.12 $Helper @HelperArgs
    } else {
        $py = Find-Python
        if (-not $py) { Fail "Python was not found and uv is not installed yet. Run again without -DryRun, or install uv first." }
        & $py $Helper @HelperArgs
    }
    if ($LASTEXITCODE -ne 0) { Fail "Step failed (see the message above)." }
}

Write-Host ""
Write-Host "cherry-architect: Cherry Studio + NVIDIA Nemotron + OmniBridge" -ForegroundColor Cyan
if ($DryRun) { Write-Host "DRY RUN: nothing will be installed or changed." -ForegroundColor Cyan }

# ------------------------------------------------------------------ checks
if ($env:OS -ne "Windows_NT") { Fail "This installer is for Windows." }
if (-not (Test-Path $CherryExe)) {
    Fail "Cherry Studio was not found at $CherryExe. Install it from https://cherry-ai.com, open it once, then run this again."
}
if (-not (Test-Path $CherryData)) {
    if ($DryRun) { Say "${Tag}Cherry Studio data folder not found yet: $CherryData" }
    else { Fail "Cherry Studio has not been opened yet. Open it once, close it, then run this again." }
}

$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($IsAdmin) {
    Write-Host "Note: this window runs as Administrator. That is not needed. Cherry Studio will not be started from here, so it does not run as Administrator. If Cherry's import windows do not appear, run this again from a normal PowerShell window." -ForegroundColor DarkYellow
}

# ------------------------------------------------------------- 1. the key
Step 1 "NVIDIA API key"
$saved = [Environment]::GetEnvironmentVariable("NVIDIA_API_KEY", "User")
$key = $null
if ($DryRun) {
    # Never asks in a dry run: uses the saved key if there is one, else a placeholder.
    if ($saved) { $key = $saved; Say "${Tag}using the saved key (not shown)" }
} elseif ($saved) {
    $ans = Read-Host "A saved NVIDIA key was found. Press Enter to use it, or type N to paste a new one"
    if ($ans -notmatch '^[Nn]') { $key = $saved }
}
if (-not $key -and -not $DryRun) {
    Say "Get a free key at https://build.nvidia.com (sign in > any model > Get API Key). It starts with nvapi-"
    $secure = Read-Host "Paste your NVIDIA API key (it stays hidden)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $key = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    $key = $key.Trim()
}
if (-not $key) {
    if ($DryRun) { $key = "nvapi-DRYRUN-PLACEHOLDER"; Say "${Tag}no key given, using a placeholder" }
    else { Fail "No key given." }
}
if (-not $key.StartsWith("nvapi-")) { Write-Host "Warning: NVIDIA keys usually start with nvapi- . Continuing anyway." -ForegroundColor DarkYellow }
$env:NVIDIA_API_KEY = $key   # this process and the helpers it starts only
if ($DryRun) {
    Say "${Tag}would save NVIDIA_API_KEY for your Windows user"
} else {
    [Environment]::SetEnvironmentVariable("NVIDIA_API_KEY", $key, "User")
    Say "Saved as NVIDIA_API_KEY for your Windows user (not shown, not written to any file)."
}

# ------------------------------------------------------- 2. uv + OmniBridge
Step 2 "uv and OmniBridge"
$script:Uv = Find-Uv
if (-not $script:Uv) {
    if ($DryRun) { Say "${Tag}would install uv with: winget install --id astral-sh.uv -e" }
    else {
        Say "Installing uv (Python tool manager) with winget..."
        winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements
        Update-PathFromRegistry
        $script:Uv = Find-Uv
        if (-not $script:Uv) { Fail "uv did not install. Install it from https://docs.astral.sh/uv/ and run this again." }
    }
} else { Say "uv found: $($script:Uv)" }

if (-not $SkipKeyCheck) {
    if ($DryRun) { Say "${Tag}would check the key with one tiny Nemotron 3 Ultra request" }
    else { Say "Checking the key with NVIDIA..."; Invoke-Helper @("check-key") }
}

$Omni = Join-Path $env:USERPROFILE ".local\bin\omnibridge.exe"
if ($script:Uv -and -not $DryRun) {
    $binDir = (& $script:Uv tool dir --bin 2>$null | Out-String).Trim()
    if ($binDir) { $Omni = Join-Path $binDir "omnibridge.exe" }
}
$toolEnv = Join-Path $env:APPDATA "uv\tools\omnibridge-mcp"
if ($script:Uv -and -not $DryRun) {
    $toolDir = (& $script:Uv tool dir 2>$null | Out-String).Trim()
    if ($toolDir) { $toolEnv = Join-Path $toolDir "omnibridge-mcp" }
}

function Test-Omni {
    # Installed AND able to run (a half-removed install still has omnibridge.exe).
    if (-not (Test-Path $Omni)) { return $false }
    $ErrorActionPreference = "Continue"
    & $Omni --version *> $null
    return ($LASTEXITCODE -eq 0)
}

function Get-OmniProcesses {
    Get-Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Path -and ($_.Path -eq $Omni -or $_.Path -like "$toolEnv\*")
    }
}

$haveOmni = Test-Path $Omni
$omniOk = Test-Omni   # only runs 'omnibridge --version', safe in a dry run too
if ($SkipOmniBridge) { Say "skipped (-SkipOmniBridge)" }
elseif ($DryRun) {
    if ($omniOk -and -not $UpdateOmniBridge) { Say "${Tag}OmniBridge installed and working at $Omni, would keep it" }
    else {
        if ($haveOmni -and -not $omniOk) { Say "${Tag}OmniBridge is installed but broken (it does not start)" }
        $busy = @(Get-OmniProcesses)
        if ($busy.Count -gt 0) { Say ("${Tag}would stop: OmniBridge is in use by {0} process(es); you would be asked to close the apps that use it" -f $busy.Count) }
        else { Say "${Tag}would run: uv tool install --force $OmniBridgeSource" }
    }
    Say "${Tag}would run: omnibridge install $OmniBridgeApps"
} else {
    if ($omniOk -and -not $UpdateOmniBridge) {
        Say "OmniBridge already installed and working: $Omni (kept; add -UpdateOmniBridge to update it)"
    } else {
        if ($haveOmni -and -not $omniOk) { Write-Host "OmniBridge is installed but broken (it does not start). Repairing it." -ForegroundColor DarkYellow }
        # Never reinstall while it runs: uv would delete half of it and then stop on the locked files.
        $busy = @(Get-OmniProcesses)
        if ($busy.Count -gt 0) {
            Write-Host ""
            Write-Host ("OmniBridge is in use by {0} running process(es), so it cannot be replaced now." -f $busy.Count) -ForegroundColor Red
            Write-Host "Close the apps that use it (Claude, Cherry Studio, LM Studio, Cursor...), or stop the OmniBridge servers with:"
            Write-Host "  Get-Process | Where-Object { `$_.Path -eq '$Omni' -or `$_.Path -like '$toolEnv\*' } | Stop-Process"
            Fail "Then run this installer again."
        }
        & $script:Uv tool install --force $OmniBridgeSource
        if ($LASTEXITCODE -ne 0) { Fail "OmniBridge did not install." }
        & $script:Uv tool update-shell | Out-Null
        $binDir = (& $script:Uv tool dir --bin | Out-String).Trim()
        if ($binDir) { $Omni = Join-Path $binDir "omnibridge.exe" }
        if (-not (Test-Omni)) { Fail "OmniBridge installed but does not start. Run '$Omni --version' to see why." }
        Say "OmniBridge installed and working."
    }
    if (-not (Test-Path $Omni)) { Fail "omnibridge.exe not found at $Omni." }
    Say "Installing the OmniBridge add-ins into your CAD apps ($OmniBridgeApps)..."
    & $Omni install $OmniBridgeApps
    if ($LASTEXITCODE -ne 0) { Write-Host "Some add-ins did not install. Run 'omnibridge apps' later to see which apps are ready." -ForegroundColor DarkYellow }
}

# ---------------------------------------------------------------- 3. skills
Step 3 "Skills"
if ($SkipSkills) { Say "skipped (-SkipSkills)" }
else {
    $a = @("skills", "--data", $CherryData)
    if ($DryRun) { $a += "--dry-run" }
    Invoke-Helper $a
}

# -------------------------------------------------------- 4+5. Cherry config
if ($Direct) {
    Step 4 "Cherry Studio settings (direct)"
    $running = Get-Process -Name "Cherry Studio" -ErrorAction SilentlyContinue
    if ($running -and -not $DryRun) {
        Say "Cherry Studio is open. Close it now (tray icon > Quit)."
        Pause-Enter "Press Enter when Cherry Studio is closed"
    }
    $a = @("direct", "--data", $CherryData, "--omnibridge", $Omni, "--install-dir", $CherryInstall)
    if ($DryRun) { $a += "--dry-run" }
    Invoke-Helper $a
    Step 5 "Architect assistant"
    Say "Created by the direct step (Nemotron 3 Ultra, OmniBridge attached)."
} else {
    Step 4 "Cherry Studio settings (Cherry's own import links)"
    if (-not (Get-Process -Name "Cherry Studio" -ErrorAction SilentlyContinue)) {
        if ($DryRun) { Say "${Tag}would start Cherry Studio" }
        elseif ($IsAdmin) {
            Say "Open Cherry Studio from the Start menu (normally, not as Administrator)."
            Pause-Enter "Press Enter when Cherry Studio is open"
        }
        else { Start-Process -FilePath $CherryExe; Say "Starting Cherry Studio..."; Start-Sleep -Seconds 10 }
    }
    $a = @("links", "--which", "provider", "--omnibridge", $Omni)
    if ($DryRun) { $a += "--dry-run" }
    Invoke-Helper $a
    Say "In Cherry Studio: a window shows the NVIDIA provider. Click OK."
    Pause-Enter "Press Enter after you clicked OK"
    if (-not $SkipOmniBridge) {
        $a = @("links", "--which", "mcp", "--omnibridge", $Omni)
        if ($DryRun) { $a += "--dry-run" }
        Invoke-Helper $a
        Say "In Cherry Studio: a window shows the OmniBridge MCP server. Click Install, then switch it on."
        Pause-Enter "Press Enter when OmniBridge is switched on"
    }
    Step 5 "Architect assistant"
    $preset = Join-Path $Repo "presets\architect-assistant.json"
    Say "In Cherry Studio: Library > Assistants > Import Assistant > choose this file:"
    Say "   $preset"
    Say "Then open the Architect assistant, pick the model 'Nemotron 3 Ultra 550B A55B' and attach the omnibridge MCP server."
    Say "Default model for all chats: Settings > Default Model > Nemotron 3 Ultra 550B A55B."
    if (-not $DryRun) { Start-Process explorer.exe "/select,`"$preset`"" }
}

# ----------------------------------------------------------------- 6. check
Step 6 "Check"
if ($DryRun) { Say "${Tag}dry run finished. Nothing was changed." }
else {
    Invoke-Helper @("verify", "--data", $CherryData)
    Say ""
    Say "Done. Restart Cherry Studio so it sees the saved key and the new skills."
    Say "Test the vision model once:  powershell -ExecutionPolicy Bypass -File `"$Repo\test-vision.ps1`""
}
Remove-Variable key -ErrorAction SilentlyContinue
$env:NVIDIA_API_KEY = $null
