param([string]$PythonPath = "")
$ErrorActionPreference = "Stop"
if (-not $PythonPath) { $PythonPath = Join-Path $PSScriptRoot ".venv\Scripts\python.exe" }
if (-not (Test-Path -LiteralPath $PythonPath)) {
    throw "No se encontró Python. Crea .venv según README.md o especifica -PythonPath."
}
$taskPython = (Resolve-Path -LiteralPath $PythonPath).Path
Push-Location $PSScriptRoot
try {
    & $taskPython -m PyInstaller --noconfirm "MIRIPS v2.spec"
    if ($LASTEXITCODE -ne 0) { throw "Falló la compilación de MIRIPS v2." }
    Write-Host "Lista: dist\MIRIPS v2\MIRIPS v2.exe. Conserva toda la carpeta; contiene datos de uso local."
} finally { Pop-Location }
