$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = (Get-Command python -ErrorAction Stop).Source
$distRoot = Join-Path $projectRoot "dist"
$workRoot = Join-Path $projectRoot "build"
$specPath = Join-Path $projectRoot "release.spec"

New-Item -ItemType Directory -Path $distRoot -Force | Out-Null
& $python -m PyInstaller --clean --noconfirm $specPath --distpath $distRoot --workpath $workRoot
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller exited with code $LASTEXITCODE"
}

$exe = Join-Path $distRoot "电商视觉工作台.exe"
if (-not (Test-Path -LiteralPath $exe -PathType Leaf)) {
    throw "Expected application was not built: $exe"
}
Get-FileHash -LiteralPath $exe -Algorithm SHA256
Write-Output "Built $exe"
