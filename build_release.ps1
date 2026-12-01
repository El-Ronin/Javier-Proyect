param(
    [string]$Version = ""
)

$ErrorActionPreference = "Stop"
$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $BaseDir "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$BuildScript = Join-Path $BaseDir "scripts\build_packages.py"
if ($Version -ne "") {
    & $PythonExe $BuildScript --version $Version
} else {
    & $PythonExe $BuildScript
}
exit $LASTEXITCODE
