# free-nemotron one-line installer.
#
#   irm https://raw.githubusercontent.com/ayoubmep/free-nemotron/v0.2.0/get.ps1 | iex
#
# Downloads this exact tagged release (never the moving main branch) to
# %LOCALAPPDATA%\free-nemotron\<version> and runs its install.ps1. Read install.ps1 first if you like:
# https://github.com/ayoubmep/free-nemotron/blob/v0.2.0/install.ps1
$ErrorActionPreference = "Stop"
$FnVersion = "v0.2.0"
$FnZip = "https://github.com/ayoubmep/free-nemotron/archive/refs/tags/$FnVersion.zip"
$FnHome = Join-Path $env:LOCALAPPDATA "free-nemotron"
$FnDir = Join-Path $FnHome $FnVersion

if (-not (Test-Path (Join-Path $FnDir "install.ps1"))) {
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("free-nemotron-" + [Guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        Write-Host "Downloading free-nemotron $FnVersion..."
        $zip = Join-Path $tmp "free-nemotron.zip"
        $oldProgress = $ProgressPreference; $ProgressPreference = "SilentlyContinue"
        try { Invoke-WebRequest -Uri $FnZip -OutFile $zip -UseBasicParsing }
        finally { $ProgressPreference = $oldProgress }
        Expand-Archive -Path $zip -DestinationPath $tmp
        $src = Get-ChildItem -Path $tmp -Directory | Where-Object { Test-Path (Join-Path $_.FullName "install.ps1") } | Select-Object -First 1
        if (-not $src) { throw "install.ps1 not found in the download" }
        New-Item -ItemType Directory -Path $FnHome -Force | Out-Null
        if (Test-Path $FnDir) { Remove-Item -Recurse -Force $FnDir }
        Move-Item -Path $src.FullName -Destination $FnDir
    } finally {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }
}

& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $FnDir "install.ps1")
