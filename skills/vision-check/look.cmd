@echo off
rem Runs look.py with whatever Python is available: uv first (installed by cherry-architect), then python.
setlocal
set "UVEXE="
for %%U in (uv.exe) do if not "%%~$PATH:U"=="" set "UVEXE=%%~$PATH:U"
if not defined UVEXE if exist "%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe" set "UVEXE=%LOCALAPPDATA%\Microsoft\WinGet\Links\uv.exe"
if not defined UVEXE if exist "%USERPROFILE%\.local\bin\uv.exe" set "UVEXE=%USERPROFILE%\.local\bin\uv.exe"
if defined UVEXE (
  "%UVEXE%" run --no-project --quiet --python 3.12 "%~dp0look.py" %*
) else (
  python "%~dp0look.py" %*
)
exit /b %ERRORLEVEL%
