<#
.SYNOPSIS
  Free AI architect assistant: Cherry Studio + NVIDIA Nemotron 3 Ultra + OmniBridge + CAD skills.

.DESCRIPTION
  You paste your NVIDIA API key once. The installer does the rest:
    1. saves the key for your Windows user (NVIDIA_API_KEY) and checks it with NVIDIA
    2. installs Cherry Studio if it is missing (winget, or the official GitHub release, checksum checked)
    3. installs uv and OmniBridge (the free MCP server for Revit, Blender and 26 more CAD apps)
    4. copies the skills (vision-check + Revit skills) into Cherry Studio
    5. sets up Cherry: NVIDIA provider with your key, Nemotron 3 Ultra as default model, OmniBridge
       switched on, and the "Architect" assistant
    6. opens Cherry Studio on a chat with the Architect

  Run it from a normal PowerShell window (not as Administrator, not from inside another app).

.PARAMETER DryRun
  Shows every step without installing or changing anything. The Cherry settings are applied to a
  throw-away copy of Cherry's database, checked, and the copy is deleted.

.PARAMETER UseLinks
  Do not write Cherry's database. Use Cherry's own import windows instead (you click OK twice and
  import the assistant yourself). The installer also does this by itself when your Cherry Studio
  version stores its settings differently from the one this was built for (2.2.x).

.PARAMETER Direct
  Write Cherry's database and stop if that is not possible (no fall-back to the import windows).

.PARAMETER NoOpen
  Do not open Cherry Studio at the end.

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
    [switch]$UseLinks,
    [switch]$Direct,
    [switch]$NoOpen,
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
$CherryDb = Join-Path $CherryData "cherrystudio.sqlite"
$Tag = ""
if ($DryRun) { $Tag = "[dry-run] " }
$ExitBadKey = 2          # cherry_setup.py exit codes
$ExitNotCompatible = 3
if ($UseLinks -and $Direct) { Write-Host "Use -UseLinks or -Direct, not both." -ForegroundColor Red; exit 1 }

function Say($text) { Write-Host $text }
function Step($n, $text) { Write-Host ""; Write-Host ("[{0}/7] {1}" -f $n, $text) -ForegroundColor Yellow }
function Fail($text) { Write-Host ""; Write-Host $text -ForegroundColor Red; $env:NVIDIA_API_KEY = $null; exit 1 }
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

function Find-CherryExe {
    $dirs = @()
    if ($CherryInstall) { $dirs += $CherryInstall }
    $dirs += @((Join-Path $env:LOCALAPPDATA "Programs\Cherry Studio"), (Join-Path $env:ProgramFiles "Cherry Studio"))
    foreach ($d in $dirs) {
        $exe = Join-Path $d "Cherry Studio.exe"
        if (Test-Path $exe) { return $exe }
    }
    return $null
}

function Get-CherryProcesses { @(Get-Process -Name "Cherry Studio" -ErrorAction SilentlyContinue) }

$script:Uv = $null
function Invoke-Helper {
    # Runs installer\cherry_setup.py; its messages go to the screen. Fails the install on an error,
    # unless -NoFail (then returns the exit code). -Capture returns the printed lines instead.
    param([string[]]$HelperArgs, [switch]$NoFail, [switch]$Capture)
    $run = {
        if ($Python) {
            & $Python $Helper @HelperArgs
        } elseif ($script:Uv) {
            & $script:Uv run --no-project --quiet --python 3.12 $Helper @HelperArgs
        } else {
            $py = Find-Python
            if (-not $py) { Fail "Python was not found and uv is not installed yet. Run again without -DryRun, or install uv first." }
            & $py $Helper @HelperArgs
        }
    }
    if ($Capture) { $lines = & $run } else { & $run | Out-Host }
    $code = $LASTEXITCODE
    if ($code -ne 0 -and -not $NoFail) { Fail "Step failed (see the message above)." }
    if ($Capture) { return $lines }
    if ($NoFail) { return $code }
}

function Read-Key {
    Say "Get a free key at https://build.nvidia.com (sign in > any model > Get API Key). It starts with nvapi-"
    $secure = Read-Host "Paste your NVIDIA API key (it stays hidden)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $k = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
    if ($k) { $k = $k.Trim() }
    return $k
}

function Install-CherryFromGitHub {
    # Official release from github.com/CherryHQ/cherry-studio. The download must match the SHA-256
    # that GitHub lists for the file, or it is deleted unopened.
    $arch = "x64"
    if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { $arch = "arm64" }
    $api = "https://api.github.com/repos/CherryHQ/cherry-studio/releases/latest"
    $rel = Invoke-RestMethod -Uri $api -Headers @{ "User-Agent" = "free-nemotron-installer"; "Accept" = "application/vnd.github+json" }
    $asset = $rel.assets | Where-Object { $_.name -match "^Cherry-Studio-[0-9.]+-win-$arch-setup\.exe$" } | Select-Object -First 1
    if (-not $asset) { throw "no Windows $arch installer in Cherry Studio release $($rel.tag_name)" }
    if (-not ($asset.digest -match '^sha256:([0-9a-fA-F]{64})$')) { throw "GitHub lists no checksum for $($asset.name); not running it" }
    $want = $Matches[1].ToLower()
    if ($asset.browser_download_url -notlike "https://github.com/CherryHQ/cherry-studio/releases/download/*") {
        throw "unexpected download address: $($asset.browser_download_url)"
    }
    $dir = Join-Path ([IO.Path]::GetTempPath()) ("free-nemotron-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $dir | Out-Null
    try {
        $file = Join-Path $dir $asset.name
        Say ("Downloading {0} ({1:N0} MB)..." -f $asset.name, ($asset.size / 1MB))
        $old = $ProgressPreference; $ProgressPreference = "SilentlyContinue"   # much faster in Windows PowerShell
        try { Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $file -UseBasicParsing }
        finally { $ProgressPreference = $old }
        $got = (Get-FileHash -Path $file -Algorithm SHA256).Hash.ToLower()
        if ($got -ne $want) { throw "checksum mismatch for $($asset.name) (expected $want, got $got); not running it" }
        Say "Checksum OK. Installing Cherry Studio $($rel.tag_name) for your user (silent)..."
        $p = Start-Process -FilePath $file -ArgumentList "/S" -Wait -PassThru
        if ($p.ExitCode -ne 0) { throw "the Cherry Studio installer stopped with code $($p.ExitCode)" }
    } finally {
        Remove-Item -Recurse -Force $dir -ErrorAction SilentlyContinue
    }
}

function Start-CherryUnelevated {
    param([string]$Exe, [string]$Url)
    if ($IsAdmin) {
        # explorer.exe starts programs and links without Administrator rights.
        if ($Url) { Start-Process explorer.exe -ArgumentList "`"$Url`"" }
        else { Start-Process explorer.exe -ArgumentList "`"$Exe`"" }
    } elseif ($Url) {
        Start-Process -FilePath $Exe -ArgumentList "`"$Url`""
    } else {
        Start-Process -FilePath $Exe
    }
}

Write-Host ""
Write-Host "free-nemotron: Cherry Studio + NVIDIA Nemotron + OmniBridge" -ForegroundColor Cyan
if ($DryRun) { Write-Host "DRY RUN: nothing will be installed or changed." -ForegroundColor Cyan }

# ------------------------------------------------------------------ checks
if ($env:OS -ne "Windows_NT") { Fail "This installer is for Windows." }
$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($IsAdmin) {
    Write-Host "Note: this window runs as Administrator. That is not needed. Cherry Studio is installed for your user and started without Administrator rights." -ForegroundColor DarkYellow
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
if (-not $key -and -not $DryRun) { $key = Read-Key }
if (-not $key) {
    if ($DryRun) { $key = "nvapi-DRYRUN-PLACEHOLDER"; Say "${Tag}no key given, using a placeholder" }
    else { Fail "No key given." }
}
if (-not $key.StartsWith("nvapi-")) { Write-Host "Warning: NVIDIA keys usually start with nvapi- . Continuing anyway." -ForegroundColor DarkYellow }
$env:NVIDIA_API_KEY = $key   # this process and the helpers it starts only

# ----------------------------------------------------- 2. uv + key check
Step 2 "uv and key check"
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

if ($SkipKeyCheck) { Say "key check skipped (-SkipKeyCheck)" }
elseif ($DryRun) { Say "${Tag}would check the key with one tiny Nemotron 3 Ultra request" }
else {
    for ($try = 1; ; $try++) {
        Say "Checking the key with NVIDIA..."
        $code = Invoke-Helper @("check-key") -NoFail
        if ($code -eq 0) { break }
        if ($code -ne $ExitBadKey -or $try -ge 3) { Fail "The key could not be checked (see above). Run this again when it is fixed." }
        $key = Read-Key
        if (-not $key) { Fail "No key given." }
        $env:NVIDIA_API_KEY = $key
    }
}
if ($DryRun) { Say "${Tag}would save NVIDIA_API_KEY for your Windows user" }
else {
    [Environment]::SetEnvironmentVariable("NVIDIA_API_KEY", $key, "User")
    Say "Saved as NVIDIA_API_KEY for your Windows user (not shown, not written to any file)."
}

# ------------------------------------------------------- 3. Cherry Studio
Step 3 "Cherry Studio"
$fresh = $false
$CherryExe = Find-CherryExe
$cherryBefore = @(Get-CherryProcesses | ForEach-Object { $_.Id })   # never stop these: they are the user's
if ($CherryExe) {
    Say "Cherry Studio found: $CherryExe"
} elseif ($DryRun) {
    Say "${Tag}Cherry Studio is not installed: would install it with winget (kangfenmao.CherryStudio), or from its GitHub release with the checksum checked"
} else {
    $fresh = $true
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Say "Installing Cherry Studio with winget (silent)..."
        winget install --id kangfenmao.CherryStudio -e --silent --accept-source-agreements --accept-package-agreements
        $CherryExe = Find-CherryExe
    }
    if (-not $CherryExe) {
        Say "Installing Cherry Studio from its official GitHub release..."
        try { Install-CherryFromGitHub } catch { Fail "Cherry Studio did not install: $($_.Exception.Message). Install it from https://cherry-ai.com and run this again." }
        $CherryExe = Find-CherryExe
    }
    if (-not $CherryExe) { Fail "Cherry Studio was installed but not found. Install it from https://cherry-ai.com and run this again." }
    Say "Cherry Studio installed: $CherryExe"
}
if ($CherryExe) { $CherryInstall = Split-Path $CherryExe }

if (-not (Test-Path $CherryDb)) {
    # Cherry creates its settings database on its first start. Start it once, wait, close it again.
    $fresh = $true
    if ($DryRun) { Say "${Tag}would start Cherry Studio once so it creates its settings, then close it" }
    else {
        Say "Starting Cherry Studio once so it creates its settings..."
        Start-CherryUnelevated -Exe $CherryExe
        $code = Invoke-Helper @("wait-ready", "--data", $CherryData, "--timeout", "180") -NoFail
        Start-Sleep -Seconds 3   # let it finish writing
        # Close only the Cherry Studio processes this installer started.
        $mine = @(Get-CherryProcesses | Where-Object { $cherryBefore -notcontains $_.Id })
        foreach ($p in $mine) { try { $p.CloseMainWindow() | Out-Null } catch {} }
        Start-Sleep -Seconds 3
        $mine | Where-Object { -not $_.HasExited } | Stop-Process -Force -ErrorAction SilentlyContinue
        $mine | ForEach-Object { try { $_.WaitForExit(15000) | Out-Null } catch {} }
        if ($code -ne 0) { Fail "Cherry Studio did not finish its first start. Open it once yourself, close it (tray icon > Quit), and run this again." }
        Say "Cherry Studio is ready."
    }
}

# ------------------------------------------------------------ 4. OmniBridge
Step 4 "OmniBridge"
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

# ---------------------------------------------------------------- 5. skills
Step 5 "Skills"
if ($SkipSkills) { Say "skipped (-SkipSkills)" }
else {
    $a = @("skills", "--data", $CherryData)
    if ($DryRun) { $a += "--dry-run" }
    Invoke-Helper $a
}

# ------------------------------------------------------- 6. Cherry settings
Step 6 "Cherry Studio settings"
$viaLinks = [bool]$UseLinks
if (-not $viaLinks) {
    if (-not $DryRun) {
        while (@(Get-CherryProcesses).Count -gt 0) {
            Say "Cherry Studio is open. Close it now (tray icon next to the clock > right-click > Quit)."
            Pause-Enter "Press Enter when Cherry Studio is closed"
        }
    }
    $a = @("direct", "--data", $CherryData, "--omnibridge", $Omni)
    if ($CherryInstall) { $a += @("--install-dir", $CherryInstall) }
    if ($fresh) { $a += "--fresh" }
    if ($DryRun) { $a += "--dry-run" }
    $code = Invoke-Helper $a -NoFail
    if ($code -eq 0) {
        if ($DryRun) { Say "${Tag}provider, default model, OmniBridge and the Architect assistant would be set up like this" }
        else { Say "Provider, default model, OmniBridge and the Architect assistant are set up." }
    } elseif ($code -eq $ExitNotCompatible -and $DryRun -and -not (Test-Path $CherryDb)) {
        Say "${Tag}Cherry has no settings yet; on a real run Cherry creates them first (step 3), then they are written here"
    } elseif ($code -eq $ExitNotCompatible -and -not $Direct) {
        Write-Host "Using Cherry Studio's own import windows instead." -ForegroundColor DarkYellow
        $viaLinks = $true
    } else {
        Fail "Step failed (see the message above)."
    }
}
if ($viaLinks) {
    if (-not $CherryExe) { Fail "Cherry Studio is not installed." }
    if (@(Get-CherryProcesses).Count -eq 0) {
        if ($DryRun) { Say "${Tag}would start Cherry Studio" }
        else { Start-CherryUnelevated -Exe $CherryExe; Say "Starting Cherry Studio..."; Start-Sleep -Seconds 10 }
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
    $preset = Join-Path $Repo "presets\architect-assistant.json"
    Say "In Cherry Studio: Library > Assistants > Import Assistant > choose this file:"
    Say "   $preset"
    Say "Then open the Architect assistant, pick the model 'Nemotron 3 Ultra 550B A55B' and attach the omnibridge MCP server."
    Say "Default model for all chats: Settings > Default Model > Nemotron 3 Ultra 550B A55B."
    if (-not $DryRun) { Start-Process explorer.exe "/select,`"$preset`"" }
}

# ------------------------------------------------------------- 7. check + open
Step 7 "Check and open"
if ($DryRun) {
    Say "${Tag}would check the setup and open Cherry Studio on the Architect chat"
    Say "${Tag}dry run finished. Nothing was changed."
} else {
    Invoke-Helper @("verify", "--data", $CherryData)
    if (-not $viaLinks -and -not $NoOpen) {
        $url = (Invoke-Helper @("open-chat", "--data", $CherryData, "--url-only") -Capture | Select-Object -Last 1)
        if ($url -like "cherrystudio://*") {
            Say "Opening Cherry Studio on the Architect chat..."
            Start-CherryUnelevated -Exe $CherryExe -Url $url
        }
    }
    Say ""
    Write-Host "Done. Type your request in the Architect chat." -ForegroundColor Green
    Say "If Cherry shows its privacy notice first, read it and accept it; the chat is behind it."
    Say "Test the vision model once:  powershell -ExecutionPolicy Bypass -File `"$Repo\test-vision.ps1`""
}
Remove-Variable key -ErrorAction SilentlyContinue
$env:NVIDIA_API_KEY = $null
