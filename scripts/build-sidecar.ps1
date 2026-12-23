param(
    [switch]$StageDesktop
)

$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SpecPath = Join-Path $RootDir "apps\api\packaging\jobn_api.spec"
$DistDir = Join-Path $RootDir "apps\api\dist"
$WorkDir = Join-Path $RootDir "apps\api\build"
$BundleDir = Join-Path $DistDir "jobn-api"
$ExePath = Join-Path $BundleDir "jobn-api.exe"
$StageDir = Join-Path $RootDir "apps\desktop\src-tauri\resources\jobn-api"

if (Test-Path $BundleDir) {
    Remove-Item -Recurse -Force $BundleDir
}
$WorkTarget = Join-Path $WorkDir "jobn-api"
if (Test-Path $WorkTarget) {
    Remove-Item -Recurse -Force $WorkTarget
}

uv run --with "pyinstaller>=6.11,<7" --project (Join-Path $RootDir "apps\api") pyinstaller `
    --noconfirm `
    --clean `
    --distpath $DistDir `
    --workpath $WorkDir `
    $SpecPath

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

if (-not (Test-Path $ExePath)) {
    throw "Expected sidecar executable not found at $ExePath"
}

Write-Host "Built sidecar onedir bundle at $BundleDir"

if ($StageDesktop) {
    if (Test-Path $StageDir) {
        Remove-Item -Recurse -Force $StageDir
    }
    New-Item -ItemType Directory -Force -Path (Split-Path $StageDir -Parent) | Out-Null
    Copy-Item -Recurse -Force $BundleDir $StageDir
    Write-Host "Staged sidecar bundle to $StageDir"
}
