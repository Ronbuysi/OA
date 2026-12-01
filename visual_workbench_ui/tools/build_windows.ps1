param(
    [string]$Python,
    [switch]$UseExistingDependencies
)

$ErrorActionPreference = "Stop"
& (Join-Path $PSScriptRoot "..\packaging\build_windows.ps1") @PSBoundParameters
