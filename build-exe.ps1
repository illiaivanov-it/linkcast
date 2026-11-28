# Builds dist\LinkCast.exe. Run from anywhere; needs PyInstaller from
# requirements-dev.txt in .venv.
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& .venv\Scripts\python -m PyInstaller --noconfirm --clean LinkCast.spec
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item dist\LinkCast.exe | Select-Object Name, Length
