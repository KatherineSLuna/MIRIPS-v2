param([string]$PythonPath = "")
$ErrorActionPreference = "Stop"
if (-not $PythonPath) { $PythonPath = Join-Path $PSScriptRoot ".venv\Scripts\python.exe" }
if (-not (Test-Path -LiteralPath $PythonPath)) {
    throw "Python was not found. Create .venv as described in README.md or specify -PythonPath."
}
$taskPython = (Resolve-Path -LiteralPath $PythonPath).Path
Push-Location $PSScriptRoot
try {
    & $taskPython -m PyInstaller --noconfirm "MIRIPS v2.spec"
    if ($LASTEXITCODE -ne 0) { throw "MIRIPS v2 could not be built." }
    Write-Host "Ready: dist\MIRIPS v2\MIRIPS v2.exe. Keep the entire folder; no review projects are bundled."
} finally { Pop-Location }
