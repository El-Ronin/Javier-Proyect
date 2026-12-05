param(
    [string]$Version = "",
    [ValidateSet("all", "standard", "ai")]
    [string]$Variant = "all"
)

$ErrorActionPreference = "Stop"
$BaseDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonExe = Join-Path $BaseDir "venv\Scripts\python.exe"
if (-not (Test-Path $PythonExe)) {
    $PythonExe = "python"
}

$BuildScript = Join-Path $BaseDir "scripts\build_packages.py"
$BuildArgs = @($BuildScript, "--variant", $Variant)
if ($Version -ne "") {
    $BuildArgs += @("--version", $Version)
}

& $PythonExe @BuildArgs
exit $LASTEXITCODE
